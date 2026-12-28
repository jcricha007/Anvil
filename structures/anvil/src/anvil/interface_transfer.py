"""Checked, bounded 3D displacement / adjoint nodal-force interface transfer.

One explicitly named, connected surface patch is admitted per operator.  This is
an algebraic transfer check, not physical qualification of a coupled simulation.
"""

from __future__ import annotations

import copy
import hashlib
import heapq
import json
import os
from pathlib import Path
import stat
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .models import CaseError, Record

MAX_INTERFACE_NODES = 20000
MAX_INTERFACE_TRIANGLES = 40000
MAX_OPERATOR_NNZ = 640000
MAX_RECORD_BYTES = 32 * 1024 * 1024
METHOD = "local_affine_mls_adjoint_v1"


class InterfaceSurface(Record):
    """Reference surface. Triangles index points; node_ids identify solver nodes."""

    kind: Literal["interface_surface"] = "interface_surface"
    units: Literal["SI"] = "SI"
    frame: str = Field(default="skyfall_body", min_length=1, max_length=120)
    patch_name: str = Field(min_length=1, max_length=120)
    normal_orientation: Literal["outward_solid", "outward_fluid"] = "outward_solid"
    node_ids: list[StrictInt] = Field(min_length=3, max_length=MAX_INTERFACE_NODES)
    points_m: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(
        min_length=3, max_length=MAX_INTERFACE_NODES
    )
    triangles: list[tuple[StrictInt, StrictInt, StrictInt]] = Field(
        min_length=1, max_length=MAX_INTERFACE_TRIANGLES
    )

    @model_validator(mode="after")
    def valid_ids(self):
        if len(self.node_ids) != len(self.points_m) or len(set(self.node_ids)) != len(self.node_ids):
            raise ValueError("Interface node_ids must be unique and match points_m ordering.")
        if any(i < 0 for i in self.node_ids):
            raise ValueError("Interface node_ids must be nonnegative solver identifiers.")
        return self


class InterfaceTransferOptions(Record):
    # Zero defaults admit only coincident points. Nonmatching admission is explicit.
    max_distance_m: FiniteFloat = Field(default=0.0, ge=0, le=1e6)
    support_radius_m: FiniteFloat | None = Field(default=None, gt=0, le=1e6)
    max_surface_gap_m: FiniteFloat = Field(default=0.0, ge=0, le=1e6)
    max_neighbors: StrictInt = Field(default=32, ge=4, le=64)
    max_condition_number: FiniteFloat = Field(default=1e6, ge=1, le=1e8)
    max_weight_l1: FiniteFloat = Field(default=2.0, ge=1, le=4)
    max_normal_angle_deg: FiniteFloat = Field(default=45.0, gt=0, le=60)
    coincidence_tolerance_m: FiniteFloat = Field(default=1e-12, gt=0, le=1e-9)
    affine_tolerance_m: FiniteFloat = Field(default=1e-10, gt=0, le=1e-8)

    @model_validator(mode="after")
    def valid_support(self):
        if self.max_distance_m > 0 and self.support_radius_m is None:
            raise ValueError("Nonmatching transfer requires an explicit support_radius_m.")
        if self.support_radius_m is not None and self.support_radius_m < self.max_distance_m:
            raise ValueError("support_radius_m must cover max_distance_m.")
        if self.max_surface_gap_m > self.max_distance_m:
            raise ValueError("Surface gap admission cannot exceed nearest-node distance admission.")
        return self


def _json(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value) -> str:
    return hashlib.sha256(_json(value)).hexdigest()


def _mesh(surface: InterfaceSurface):
    points = np.asarray(surface.points_m, dtype=float)
    triangles = np.asarray(surface.triangles, dtype=np.int64)
    if np.max(np.abs(points)) > 1e6:
        raise CaseError("Interface coordinates exceed the 1e6 m numerical bound.")
    if triangles.min() < 0 or triangles.max() >= len(points):
        raise CaseError("Interface triangle references an unknown local node index.")
    if len({tuple(p) for p in surface.points_m}) != len(points):
        raise CaseError("Duplicate interface coordinates are ambiguous; provide separate patches.")
    if len({tuple(sorted(t)) for t in surface.triangles}) != len(triangles):
        raise CaseError("Duplicate interface triangles are unsupported.")
    normals = np.zeros_like(points)
    adjacency = [dict() for _ in points]
    incident = [set() for _ in points]
    edges = {}
    for k, (a, b, c) in enumerate(triangles):
        cross = np.cross(points[b] - points[a], points[c] - points[a])
        longest = max(np.linalg.norm(points[b] - points[a]), np.linalg.norm(points[c] - points[a]),
                      np.linalg.norm(points[c] - points[b]))
        if longest <= 1e-12 or np.linalg.norm(cross) <= 1e-12 * longest * longest:
            raise CaseError("Degenerate interface triangle or unsupported geometric scale.")
        for node in (a, b, c):
            normals[node] += cross
            incident[node].add(k)
        for i, j in ((a, b), (b, c), (c, a)):
            edge = (min(i, j), max(i, j))
            signs = edges.setdefault(edge, [])
            signs.append(1 if i < j else -1)
            if len(signs) > 2 or (len(signs) == 2 and signs[0] == signs[1]):
                raise CaseError("Interface must be consistently oriented and edge-manifold.")
            distance = float(np.linalg.norm(points[j] - points[i]))
            adjacency[i][int(j)] = distance
            adjacency[j][int(i)] = distance
    seen, pending = {0}, [0]
    while pending:
        for j in adjacency[pending.pop()]:
            if j not in seen:
                seen.add(j)
                pending.append(j)
    if len(seen) != len(points):
        raise CaseError("Disconnected or unused interface nodes require separate named patches.")
    for node, faces in enumerate(incident):
        if len(faces) > 128:
            raise CaseError("Interface vertex exceeds the bounded 128-face local support budget.")
        # The link of a manifold vertex is one cycle (interior) or path (boundary).
        # Edge-manifold checks alone admit two sheets pinched at one shared vertex.
        link = {}
        for face in faces:
            others = [int(v) for v in triangles[face] if v != node]
            a, b = others
            link.setdefault(a, set()).add(b)
            link.setdefault(b, set()).add(a)
        boundary_ends = sum(len(neighbors) == 1 for neighbors in link.values())
        if boundary_ends not in (0, 2) or any(len(neighbors) > 2 for neighbors in link.values()):
            raise CaseError("Interface vertex fan is not manifold; split pinched sheets into patches.")
        visited, pending = {next(iter(link))}, [next(iter(link))]
        while pending:
            for neighbor in link[pending.pop()]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    pending.append(neighbor)
        if len(visited) != len(link):
            raise CaseError("Interface vertex fan is disconnected; split pinched sheets into patches.")
    lengths = np.linalg.norm(normals, axis=1)
    if np.any(lengths <= 1e-30):
        raise CaseError("Interface nodal normals cancel; split sharp or folded surfaces into patches.")
    normals /= lengths[:, None]
    if surface.normal_orientation == "outward_fluid":
        normals *= -1
    return points, triangles, normals, adjacency, incident


def _triangle_distance(point, triangle):
    """Euclidean point/closed-triangle distance, including boundary segments."""
    a, b, c = triangle
    ab, ac = b - a, c - a
    normal = np.cross(ab, ac)
    normal /= np.linalg.norm(normal)
    projected = point - np.dot(point - a, normal) * normal
    uv = np.linalg.lstsq(np.column_stack((ab, ac)), projected - a, rcond=None)[0]
    if uv[0] >= 0 and uv[1] >= 0 and uv.sum() <= 1:
        return float(abs(np.dot(point - a, normal)))
    distances = []
    for start, end in ((a, b), (b, c), (c, a)):
        edge = end - start
        fraction = np.clip(np.dot(point - start, edge) / np.dot(edge, edge), 0, 1)
        distances.append(np.linalg.norm(point - start - fraction * edge))
    return float(min(distances))


def _neighbors(seed, point, normal, points, normals, adjacency, options):
    """Bounded shortest-edge paths avoid jumping between nearby folded sheets."""
    radius = options.support_radius_m
    cosine = np.cos(np.deg2rad(options.max_normal_angle_deg))
    queue, distances, selected = [(0.0, seed)], {seed: 0.0}, []
    popped = 0
    while queue and len(selected) < options.max_neighbors:
        distance, node = heapq.heappop(queue)
        if distance != distances[node]:
            continue
        popped += 1
        if popped > 1024:
            raise CaseError("Interface support search exceeded its bounded topology walk.")
        if distance > radius:
            break
        if np.linalg.norm(points[node] - point) > radius or np.dot(normals[node], normal) < cosine:
            continue  # Do not cross incompatible normals to reach another sheet.
        selected.append(node)
        for neighbor, length in adjacency[node].items():
            candidate = distance + length
            if candidate <= radius and candidate < distances.get(neighbor, np.inf):
                distances[neighbor] = candidate
                heapq.heappush(queue, (candidate, neighbor))
    return np.asarray(selected, dtype=np.int64)


def _weights(point, points, options):
    offsets = points - point
    scale = float(np.max(np.linalg.norm(offsets, axis=1)))
    a = np.vstack((np.ones(len(points)), (offsets / scale).T))
    # Positive Gaussian weights on an explicitly bounded topological support.
    root_weight = np.exp(-2.0 * np.sum((offsets / scale) ** 2, axis=1))
    u, singular, vt = np.linalg.svd(a * root_weight, full_matrices=False)
    rank = int(np.sum(singular > singular[0] * 1e-12))
    if rank < 3:
        raise CaseError("Local interface support has insufficient affine rank.")
    condition = float(singular[0] / singular[rank - 1])
    if condition > options.max_condition_number:
        raise CaseError("Local interface affine system exceeds the conditioning limit.")
    rhs = np.array([1.0, 0.0, 0.0, 0.0])
    weights = root_weight * (vt[:rank].T @ ((u[:, :rank].T @ rhs) / singular[:rank]))
    coordinate_error = float(np.linalg.norm(weights @ offsets))
    if abs(weights.sum() - 1) > 1e-10 or coordinate_error > options.affine_tolerance_m:
        raise CaseError("Target is outside the affine support (including off-plane rank loss).")
    if np.sum(np.abs(weights)) > options.max_weight_l1 + 1e-12:
        raise CaseError("Local interface extrapolation exceeds the weight-L1 limit.")
    return weights, condition, rank


class CheckedInterfaceTransfer:
    """Built by build_interface_transfer; data ordering is always node_ids ordering."""

    def __init__(self, structure, fluid, options, matrix, proof):
        self._structure = structure.model_dump(mode="json")
        self._fluid = fluid.model_dump(mode="json")
        self._options = options.model_dump(mode="json")
        self._matrix = matrix.copy()
        self._proof = copy.deepcopy(proof)
        for array in (self._matrix.data, self._matrix.indices, self._matrix.indptr):
            array.flags.writeable = False

    @property
    def structure(self):
        return InterfaceSurface.model_validate(self._structure)

    @property
    def fluid(self):
        return InterfaceSurface.model_validate(self._fluid)

    @property
    def proof(self):
        return copy.deepcopy(self._proof)

    @property
    def matrix(self):
        """An independent CSR copy, never the authoritative operator."""
        return self._matrix.copy()

    def _field(self, values, count, label):
        field = np.asarray(values, dtype=float)
        if field.shape != (count, 3) or not np.all(np.isfinite(field)):
            raise CaseError(f"{label} must be a finite ({count}, 3) array in interface node_ids order.")
        return field

    def displacements(self, structure_displacements_m):
        values = self._field(structure_displacements_m, self._matrix.shape[1], "Structural displacement")
        result = np.asarray(self._matrix @ values)
        if not np.all(np.isfinite(result)):
            raise CaseError("Transferred displacements overflowed the finite numerical range.")
        return result

    def forces(self, fluid_nodal_forces_n):
        # Forces already include integration area and sign; pressure is not a force.
        values = self._field(fluid_nodal_forces_n, self._matrix.shape[0], "Fluid nodal force")
        result = np.asarray(self._matrix.T @ values)
        if not np.all(np.isfinite(result)):
            raise CaseError("Transferred forces overflowed the finite numerical range.")
        return result

    def audit(self, structure_displacements_m, fluid_nodal_forces_n):
        us = self._field(structure_displacements_m, self._matrix.shape[1], "Structural displacement")
        ff = self._field(fluid_nodal_forces_n, self._matrix.shape[0], "Fluid nodal force")
        uf, fs = self.displacements(us), self.forces(ff)
        xs = np.asarray(self._structure["points_m"])
        xf = np.asarray(self._fluid["points_m"])
        origin = xs[0]
        force_error = float(np.linalg.norm(fs.sum(axis=0) - ff.sum(axis=0)))
        moment_error = float(np.linalg.norm(np.cross(xs - origin, fs).sum(axis=0)
                                           - np.cross(xf - origin, ff).sum(axis=0)))
        current_moment_error = float(np.linalg.norm(np.cross(xs + us - origin, fs).sum(axis=0)
                                                   - np.cross(xf + uf - origin, ff).sum(axis=0)))
        work_s, work_f = float(np.sum(us * fs)), float(np.sum(uf * ff))
        force_scale = max(float(np.sum(np.linalg.norm(ff, axis=1))), 1.0)
        length = max(float(np.max(np.linalg.norm(xf - origin, axis=1))),
                     float(np.max(np.linalg.norm(uf, axis=1))), 1.0)
        work_scale = max(float(np.sum(np.abs(us * fs))), float(np.sum(np.abs(uf * ff))), 1.0)
        result = {
            "force_error_n": force_error,
            "reference_moment_error_nm": moment_error,
            "deformed_moment_error_nm": current_moment_error,
            "virtual_work_error_j": abs(work_s - work_f),
            "structure_virtual_work_j": work_s, "fluid_virtual_work_j": work_f,
            "force_relative_error": force_error / force_scale,
            "moment_relative_error": max(moment_error, current_moment_error) / (force_scale * length),
            "virtual_work_relative_error": abs(work_s - work_f) / work_scale,
            "moment_origin_m": origin.tolist(),
            "operator_sha256": self._proof["operator_sha256"],
            "physical_qualification": False,
        }
        if not all(np.isfinite(value) for value in result.values() if isinstance(value, float)):
            raise CaseError("Interface audit overflowed the finite numerical range.")
        result["passed"] = max(result["force_relative_error"], result["moment_relative_error"],
                               result["virtual_work_relative_error"]) <= 2e-9
        return result

    def to_record(self):
        payload = {"kind": "interface_transfer", "schema_version": "1.0", "method": METHOD,
                   "structure": copy.deepcopy(self._structure), "fluid": copy.deepcopy(self._fluid),
                   "options": copy.deepcopy(self._options), "operator": _matrix_record(self._matrix),
                   "proof": self.proof}
        return {**payload, "record_sha256": _digest(payload)}


def _matrix_record(matrix):
    return {"shape": list(matrix.shape), "indptr": matrix.indptr.tolist(),
            "indices": matrix.indices.tolist(), "data": matrix.data.tolist()}


def build_interface_transfer(structure: InterfaceSurface | dict, fluid: InterfaceSurface | dict,
                             options: InterfaceTransferOptions | dict | None = None):
    """Build a checked CSR H; default options accept coincident geometry only."""
    try:
        from scipy.sparse import csr_matrix
        from scipy.spatial import cKDTree
    except ImportError as exc:
        raise CaseError("3D interface transfer requires ANVIL's scipy coupling extra.") from exc
    structure = InterfaceSurface.model_validate(structure.model_dump() if isinstance(structure, InterfaceSurface) else structure)
    fluid = InterfaceSurface.model_validate(fluid.model_dump() if isinstance(fluid, InterfaceSurface) else fluid)
    options = InterfaceTransferOptions.model_validate(options.model_dump() if isinstance(options, InterfaceTransferOptions) else options or {})
    if structure.frame != fluid.frame or structure.patch_name != fluid.patch_name:
        raise CaseError("Interface frames and explicit patch_name must agree; no implicit transform is applied.")
    xs, ts, ns, adjacency, incident = _mesh(structure)
    xf, _, nf, _, _ = _mesh(fluid)
    if len(xf) * options.max_neighbors > MAX_OPERATOR_NNZ:
        raise CaseError("Interface operator exceeds the bounded sparse allocation budget.")
    tree = cKDTree(xs)
    if np.any(tree.query(xs, k=2)[0][:, 1] <= options.coincidence_tolerance_m):
        raise CaseError("Distinct structural nodes lie within coincidence tolerance; mapping is ambiguous.")
    nearest, seeds = tree.query(xf, k=1)
    rows, cols, values = [], [], []
    row_proofs = []
    cosine = np.cos(np.deg2rad(options.max_normal_angle_deg))
    for i, (point, distance, seed) in enumerate(zip(xf, nearest, seeds)):
        seed = int(seed)
        if np.dot(ns[seed], nf[i]) < cosine:
            raise CaseError(f"Interface row {i}: nearest normals disagree; split or reorient the patch.")
        coincident = distance <= options.coincidence_tolerance_m
        if coincident:
            candidates, weights, condition, rank = np.array([seed]), np.array([1.0]), 1.0, 1
            gap = float(distance)
        else:
            if distance > options.max_distance_m or options.support_radius_m is None:
                raise CaseError(f"Interface row {i}: nearest node exceeds max_distance_m; nonmatching admission is explicit.")
            candidates = _neighbors(seed, point, nf[i], xs, ns, adjacency, options)
            if len(candidates) < 3:
                raise CaseError(f"Interface row {i}: insufficient connected local support.")
            local_triangles = set().union(*(incident[node] for node in candidates))
            gap = min(_triangle_distance(point, xs[ts[t]]) for t in local_triangles)
            if gap > options.max_surface_gap_m + options.coincidence_tolerance_m:
                raise CaseError(f"Interface row {i}: target exceeds max_surface_gap_m.")
            weights, condition, rank = _weights(point, xs[candidates], options)
        rows.extend([i] * len(candidates))
        cols.extend(candidates.tolist())
        values.extend(weights.tolist())
        row_proofs.append({"coincident": bool(coincident), "neighbors": len(candidates),
                           "nearest_distance_m": float(distance), "surface_gap_m": gap,
                           "condition_number": condition, "affine_rank": rank,
                           "weight_l1": float(np.sum(np.abs(weights)))})
    matrix = csr_matrix((values, (rows, cols)), shape=(len(xf), len(xs)))
    matrix.sort_indices()
    partition_error = float(np.max(np.abs(np.asarray(matrix.sum(axis=1)).ravel() - 1)))
    # Centering prevents a large common origin from hiding loss of affine reproduction.
    coordinate_error = float(np.max(np.linalg.norm(matrix @ (xs - xs[0]) - (xf - xs[0]), axis=1)))
    if partition_error > 1e-10 or coordinate_error > options.affine_tolerance_m:
        raise CaseError("Assembled interface operator failed partition or affine reproduction.")
    proof = {"method": METHOD, "structure_sha256": _digest(structure.model_dump(mode="json")),
             "fluid_sha256": _digest(fluid.model_dump(mode="json")),
             "options_sha256": _digest(options.model_dump(mode="json")),
             "operator_sha256": _digest(_matrix_record(matrix)),
             "partition_error": partition_error, "affine_error_m": coordinate_error,
             "nnz": int(matrix.nnz), "rows": row_proofs,
             "physical_qualification": False}
    return CheckedInterfaceTransfer(structure, fluid, options, matrix, proof)


def validate_interface_transfer_record(record: dict) -> CheckedInterfaceTransfer:
    """Rebuild every weight from sources; hashing alone never admits an operator."""
    if len(_json(record)) > MAX_RECORD_BYTES:
        raise CaseError("Interface-transfer record exceeds the bounded JSON size.")
    keys = {"kind", "schema_version", "method", "structure", "fluid", "options", "operator", "proof", "record_sha256"}
    if set(record) != keys or record["kind"] != "interface_transfer" or record["schema_version"] != "1.0" or record["method"] != METHOD:
        raise CaseError("Unknown interface-transfer record schema or method.")
    payload = {k: v for k, v in record.items() if k != "record_sha256"}
    if record["record_sha256"] != _digest(payload):
        raise CaseError("Interface-transfer record digest mismatch.")
    checked = build_interface_transfer(record["structure"], record["fluid"], record["options"])
    # Exact canonical replay is intentional: changed numerical environments must rebuild.
    if checked.to_record() != record:
        raise CaseError("Interface-transfer operator/proof does not match independent source reconstruction.")
    return checked


def write_interface_transfer(path: str | Path, transfer: CheckedInterfaceTransfer):
    data = _json(transfer.to_record()) + b"\n"
    if len(data) > MAX_RECORD_BYTES:
        raise CaseError("Interface-transfer record exceeds the bounded JSON size.")
    path = Path(path).absolute()
    _no_link_path(path, allow_missing_leaf=True)
    with path.open("xb") as stream:
        stream.write(data)


def read_interface_transfer(path: str | Path) -> CheckedInterfaceTransfer:
    path = Path(path).absolute()
    _no_link_path(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_RECORD_BYTES:
            raise CaseError("Interface-transfer evidence must be a bounded regular file.")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(before.st_size + 1)
        after = os.fstat(fd)
        identity = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        if len(data) != before.st_size or identity(before) != identity(after):
            raise CaseError("Interface-transfer evidence changed while reading.")
    finally:
        os.close(fd)
    from .beam_archives import _json as strict_json
    return validate_interface_transfer_record(strict_json(data, "interface transfer"))


def _no_link_path(path: Path, *, allow_missing_leaf=False):
    # Keep this pure transfer module independent of the optional Whisper package.
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            if item == path and allow_missing_leaf:
                continue
            raise
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise CaseError("Linked interface-transfer evidence paths are not admitted.")
