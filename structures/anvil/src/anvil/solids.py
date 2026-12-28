"""SI contracts and verification mathematics for quadratic 3D solid elements.

This module evaluates shape functions, loads and checks; it never solves a finite
 element system. Production solutions come from the native CalculiX process.
C3D10 order: corners 1..4, edges 12,23,31,14,24,34 (also VTK order).
"""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_serializer, model_validator
from .models import Record, Material, CaseError

MAX_SOLID_NODES = 150000
MAX_SOLID_ELEMENTS = 75000

EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
# Outward oriented faces of a positively oriented tetrahedron; CCX P1..P4.
FACES = ((0, 2, 1, 6, 5, 4), (0, 1, 3, 4, 8, 7), (1, 2, 3, 5, 9, 8), (2, 0, 3, 6, 7, 9))
A, B = 0.5854101966249685, 0.1381966011250105
GAUSS = np.array([[A, B, B, B], [B, A, B, B], [B, B, A, B], [B, B, B, A]])
# Dunavant degree-five triangle rule, weights sum to 1/2.
TRI_Q = [((1 / 3, 1 / 3, 1 / 3), 0.1125)]
for a, b, w in [
    (0.059715871789770, 0.470142064105115, 0.066197076394253),
    (0.797426985353087, 0.101286507323456, 0.062969590272414),
]:
    TRI_Q += [((a, b, b), w), ((b, a, b), w), ((b, b, a), w)]


def shape(l):
    l = np.asarray(l)
    dl = np.array([[-1.0, -1.0, -1.0], [1, 0, 0], [0, 1, 0], [0, 0, 1]])
    n = np.r_[l * (2 * l - 1), [4 * l[i] * l[j] for i, j in EDGES]]
    d = np.vstack(
        [
            (4 * l - 1)[:, None] * dl,
            [4 * (l[i] * dl[j] + l[j] * dl[i]) for i, j in EDGES],
        ]
    )
    return n, d


def gradients(x, l):
    n, d = shape(l)
    jac = x.T @ d
    return n, d @ np.linalg.inv(jac), float(np.linalg.det(jac))


def elasticity(material):
    e, v = material.young_modulus_pa, material.poisson_ratio
    mu = e / (2 * (1 + v))
    lam = e * v / ((1 + v) * (1 - 2 * v))
    c = np.zeros((6, 6))
    c[:3, :3] = lam
    np.fill_diagonal(c[:3, :3], lam + 2 * mu)
    c[3:, 3:] = np.eye(3) * mu
    return c


def strain_vector(u, g):
    h = u.T @ g
    return np.array(
        [
            h[0, 0],
            h[1, 1],
            h[2, 2],
            h[0, 1] + h[1, 0],
            h[1, 2] + h[2, 1],
            h[2, 0] + h[0, 2],
        ]
    )


def stress_invariants(stress):
    s = np.asarray(stress, float)
    vm = np.sqrt(
        0.5
        * (
            (s[..., 0] - s[..., 1]) ** 2
            + (s[..., 1] - s[..., 2]) ** 2
            + (s[..., 2] - s[..., 0]) ** 2
        )
        + 3 * np.sum(s[..., 3:] ** 2, axis=-1)
    )
    t = np.zeros(s.shape[:-1] + (3, 3))
    t[..., 0, 0] = s[..., 0]
    t[..., 1, 1] = s[..., 1]
    t[..., 2, 2] = s[..., 2]
    t[..., 0, 1] = t[..., 1, 0] = s[..., 3]
    t[..., 1, 2] = t[..., 2, 1] = s[..., 4]
    t[..., 2, 0] = t[..., 0, 2] = s[..., 5]
    return vm, np.linalg.eigvalsh(t)[..., ::-1]


class SolidGeometry(Record):
    schema_version: Literal["1.0"] = "1.0"
    shape: Literal["box", "cylinder", "step", "iges", "brep"] = "box"
    length_m: FiniteFloat = Field(default=0.5, ge=1e-5, le=100)
    width_m: FiniteFloat = Field(default=0.05, ge=1e-5, le=100)
    height_m: FiniteFloat = Field(default=0.05, ge=1e-5, le=100)
    radius_m: FiniteFloat = Field(default=0.025, ge=1e-5, le=100)
    mesh_size_m: FiniteFloat = Field(default=0.025, ge=1e-6, le=100)
    step_units: Literal["m", "mm", "cm", "in"] = "mm"
    cad_mesh_profile: Literal["standard", "thin_features"] = "standard"

    @model_serializer(mode="wrap")
    def preserve_legacy_profile_identity(self, handler):
        data = handler(self)
        # Archives predating CAD profiles omitted this key. Preserve their
        # canonical request hashes, while retaining explicit newer profiles.
        if "cad_mesh_profile" not in self.model_fields_set and self.cad_mesh_profile == "standard":
            data.pop("cad_mesh_profile", None)
        return data

    def matches_provenance(self, recorded):
        if not isinstance(recorded, dict):
            return False
        expected = self.model_dump(mode="json")
        recorded = dict(recorded)
        # Only the omitted legacy default is interchangeable. Every other
        # recorded field (including unknown or missing fields) still must match.
        if self.cad_mesh_profile == "standard" and recorded.get("cad_mesh_profile", "standard") == "standard":
            recorded.pop("cad_mesh_profile", None)
            expected.pop("cad_mesh_profile", None)
        return recorded == expected


class SolidMesh(Record):
    schema_version: Literal["1.0"] = "1.0"
    units: Literal["SI"] = "SI"
    element_type: Literal["C3D10"] = "C3D10"
    nodes: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(
        min_length=10, max_length=MAX_SOLID_NODES
    )
    tetrahedra: list[
        tuple[
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
            StrictInt,
        ]
    ] = Field(min_length=1, max_length=MAX_SOLID_ELEMENTS)
    face_regions: dict[str, list[tuple[StrictInt, StrictInt]]] = Field(
        default_factory=dict
    )
    provenance: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_mesh(self):
        x = np.asarray(self.nodes)
        t = np.asarray(self.tetrahedra)
        if t.min() < 0 or t.max() >= len(x) or len(np.unique(t)) != len(x):
            raise ValueError("Invalid or unused solid mesh node IDs.")
        if any(len(set(row)) != 10 for row in t):
            raise ValueError("Repeated node in a C3D10 element.")
        if len({tuple(sorted(row[:4])) for row in t}) != len(t):
            raise ValueError("Duplicate tetrahedron.")
        faces = {}
        neighbours = [set() for _ in t]
        for e, row in enumerate(t):
            for f, local in enumerate(FACES, 1):
                key = tuple(sorted(row[list(local[:3])]))
                faces.setdefault(key, []).append(
                    (e, f, tuple(sorted(row[list(local)])))
                )
        boundary = set()
        for entries in faces.values():
            if len(entries) > 2:
                raise ValueError("Non-manifold solid mesh face.")
            if len(entries) == 2:
                a, b = entries
                if a[2] != b[2]:
                    raise ValueError("Nonconforming quadratic face.")
                neighbours[a[0]].add(b[0])
                neighbours[b[0]].add(a[0])
            else:
                boundary.add(entries[0][:2])
        seen = {0}
        todo = [0]
        while todo:
            for e in neighbours[todo.pop()] - seen:
                seen.add(e)
                todo.append(e)
        if len(seen) != len(t):
            raise ValueError("This release requires one connected solid body.")
        for name, group in self.face_regions.items():
            if (
                not name
                or len(name) > 80
                or not group
                or len(set(group)) != len(group)
                or any(tuple(pair) not in boundary for pair in group)
            ):
                raise ValueError(
                    "Face regions must contain unique exterior (element, CCX face) pairs."
                )
        # Check quadratic Jacobians at quadrature, corners, mid-edges and centroid.
        samples = np.vstack(
            [
                GAUSS,
                np.eye(4),
                np.full((1, 4), 0.25),
                [(np.eye(4)[i] + np.eye(4)[j]) / 2 for i, j in EDGES],
            ]
        )
        xx = x[t]
        for l in samples:
            _, d = shape(l)
            j = np.einsum("eni,nj->eij", xx, d)
            det = np.linalg.det(j)
            scale = np.linalg.norm(j, axis=1).prod(axis=1)
            if np.any(det <= 1e-6 * np.maximum(scale, 1e-300)):
                raise ValueError(
                    "Inverted, degenerate or severely distorted C3D10 element."
                )
        return self

    def region_nodes(self, name):
        if name not in self.face_regions:
            raise CaseError(f"Unknown solid face region: {name}")
        t = np.asarray(self.tetrahedra)
        return sorted(
            {
                int(t[e, FACES[f - 1][j]])
                for e, f in self.face_regions[name]
                for j in range(6)
            }
        )


class SolidSupport(Record):
    node: StrictInt = Field(ge=0)
    dofs: list[StrictInt] = Field(
        default_factory=lambda: [1, 2, 3], min_length=1, max_length=3
    )

    @model_validator(mode="after")
    def valid(self):
        if len(set(self.dofs)) != len(self.dofs) or not set(self.dofs) <= {1, 2, 3}:
            raise ValueError("Solid support DOFs must be unique translations 1, 2, 3.")
        return self


class SolidForce(Record):
    node: StrictInt = Field(ge=0)
    force_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class SolidSurfaceLoad(Record):
    region: str = Field(min_length=1)
    pressure_pa: FiniteFloat = 0.0
    total_force_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def valid(self):
        if self.pressure_pa != 0 and any(self.total_force_n):
            raise ValueError(
                "Choose either inward pressure or a total vector force per surface load."
            )
        return self


class SolidCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["solid3d"] = "solid3d"
    units: Literal["SI"] = "SI"
    name: str = Field(default="3D solid model", min_length=1, max_length=200)
    mesh: SolidMesh
    material: Material = Field(
        default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.3)
    )
    supports: list[SolidSupport] = Field(min_length=1)
    forces: list[SolidForce] = Field(default_factory=list)
    surface_loads: list[SolidSurfaceLoad] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid(self):
        x = np.asarray(self.mesh.nodes)
        scale = np.ptp(x, axis=0).max()
        local = (x - x.mean(axis=0)) / scale
        rows = []
        fixed = set()
        for s in self.supports:
            if s.node >= len(x):
                raise ValueError("Unknown support node.")
            a, b, c = local[s.node]
            r = np.array(
                [[1, 0, 0, 0, c, -b], [0, 1, 0, -c, 0, a], [0, 0, 1, b, -a, 0]]
            )
            for d in s.dofs:
                if (s.node, d) in fixed:
                    raise ValueError("Duplicate solid support DOF.")
                fixed.add((s.node, d))
                rows.append(r[d - 1])
        if np.linalg.matrix_rank(rows, tol=1e-10) < 6:
            raise ValueError("Restrain all six solid rigid-body modes.")
        for f in self.forces:
            if f.node >= len(x):
                raise ValueError("Unknown force node.")
        for s in self.surface_loads:
            if s.region not in self.mesh.face_regions:
                raise ValueError("Unknown load face region.")
        if self.material.poisson_ratio > 0.49:
            raise ValueError(
                "Nearly incompressible solids require a separately qualified element formulation (nu <= 0.49)."
            )
        return self


def surface_quadrature(mesh, pair):
    e, f = pair
    ids = np.asarray(mesh.tetrahedra[e])[list(FACES[f - 1])]
    # A face needs six nodes. Converting every node for each loaded face makes
    # full-aircraft load assembly scale with faces * total mesh nodes.
    xyz = np.asarray([mesh.nodes[int(i)] for i in ids])
    dl = np.array([[-1.0, -1.0], [1, 0], [0, 1]])
    for l, w in TRI_Q:
        l = np.asarray(l)
        n = np.r_[l * (2 * l - 1), 4 * l[0] * l[1], 4 * l[1] * l[2], 4 * l[2] * l[0]]
        d = np.vstack(
            [
                (4 * l - 1)[:, None] * dl,
                4 * (l[0] * dl[1] + l[1] * dl[0]),
                4 * (l[1] * dl[2] + l[2] * dl[1]),
                4 * (l[2] * dl[0] + l[0] * dl[2]),
            ]
        )
        tang = xyz.T @ d
        normal = np.cross(tang[:, 0], tang[:, 1])
        yield ids, n, normal, w


def applied_forces(case, *, include_pressure=True):
    loads = np.zeros((len(case.mesh.nodes), 3))
    for f in case.forces:
        loads[f.node] += f.force_n
    for s in case.surface_loads:
        if not include_pressure and not any(s.total_force_n):
            continue
        group = case.mesh.face_regions[s.region]
        area = sum(
            np.linalg.norm(normal) * w
            for pair in group
            for _, _, normal, w in surface_quadrature(case.mesh, pair)
        )
        if area <= 0:
            raise CaseError("Zero-area load surface.")
        for pair in group:
            for ids, n, normal, w in surface_quadrature(case.mesh, pair):
                force = (
                    np.array(s.total_force_n) / area * np.linalg.norm(normal)
                    - (s.pressure_pa * normal if include_pressure else 0)
                ) * w
                np.add.at(loads, ids, n[:, None] * force)
    return loads


def solid_preset(mesh, mode="cantilever", force_n=-100.0):
    x = np.asarray(mesh.nodes)
    left = mesh.region_nodes("xmin")
    right = "xmax"
    if mode == "tension":
        supports = [SolidSupport(node=i, dofs=[1]) for i in left]
        # Remove only transverse rigid motion without preventing Poisson contraction.
        anchor = min(left, key=lambda i: np.linalg.norm(x[i] - x.min(axis=0)))
        candidates = [i for i in left if np.linalg.norm(x[i] - x[anchor]) > 1e-10]
        other = max(candidates, key=lambda i: abs(x[i, 1] - x[anchor, 1]))
        supports += [
            SolidSupport(node=anchor, dofs=[2, 3]),
            SolidSupport(node=other, dofs=[3]),
        ]
        vector = (abs(force_n), 0.0, 0.0)
    else:
        supports = [SolidSupport(node=i) for i in left]
        vector = (0.0, 0.0, force_n)
    return SolidCase(
        name="Solid " + mode,
        mesh=mesh,
        supports=supports,
        surface_loads=[SolidSurfaceLoad(region=right, total_force_n=vector)],
    )
