"""Explicit SI one-way transfers with force, moment and rigid-work conservation."""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .io import case_digest
from .structural import StructuralCase, StructuralLoad


class PressureSurface(Record):
    schema_version: Literal["1.0"] = "1.0"
    units: Literal["SI"] = "SI"
    points_m: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(
        min_length=3, max_length=10000
    )
    triangles: list[tuple[StrictInt, StrictInt, StrictInt]] = Field(
        min_length=1, max_length=20000
    )
    pressure_pa: list[FiniteFloat]
    rotation: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(
        default_factory=lambda: [(1, 0, 0), (0, 1, 0), (0, 0, 1)],
        min_length=3,
        max_length=3,
    )
    translation_m: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0, 0, 0)
    max_offset_m: FiniteFloat = Field(default=0.001, ge=0, le=1000)

    @model_validator(mode="after")
    def valid_surface(self):
        R = np.array(self.rotation)
        if (
            not np.allclose(R.T @ R, np.eye(3), rtol=0, atol=1e-10)
            or abs(np.linalg.det(R) - 1) > 1e-10
        ):
            raise ValueError("Rotation must be a proper orthonormal 3D matrix.")
        if len(self.pressure_pa) != len(self.triangles):
            raise ValueError("Supply one constant pressure per source face.")
        points = np.array(self.points_m)
        seen = set()
        if (
            np.max(np.abs(points)) > 1e6
            or max(abs(v) for v in self.translation_m) > 1e6
            or max(abs(v) for v in self.pressure_pa) > 1e12
        ):
            raise ValueError(
                "Pressure coordinates/translation must be within 1000 km; pressure at most 1e12 Pa."
            )
        for tri in self.triangles:
            if (
                len(set(tri)) != 3
                or min(tri) < 0
                or max(tri) >= len(points)
                or tuple(sorted(tri)) in seen
            ):
                raise ValueError("Invalid/duplicate pressure face.")
            seen.add(tuple(sorted(tri)))
        return self


def _locate(points, triangles, queries):
    if len(queries) * len(triangles) > 2_000_000:
        raise CaseError(
            "Transfer exceeds the 2 million face-search budget; partition the interface."
        )
    xy = np.array(points)
    tris = np.array(triangles)
    p = xy[tris]
    a = p[:, 1] - p[:, 0]
    b = p[:, 2] - p[:, 0]
    det = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
    found = []
    for q in queries:
        v = q - p[:, 0]
        u = (v[:, 0] * b[:, 1] - v[:, 1] * b[:, 0]) / det
        w = (a[:, 0] * v[:, 1] - a[:, 1] * v[:, 0]) / det
        weights = np.column_stack([1 - u - w, u, w])
        ids = np.flatnonzero((weights >= -1e-10).all(axis=1))
        if not len(ids):
            raise CaseError(
                "An interface point lies outside the target mesh; transfer was rejected."
            )
        i = int(ids[0])
        N = np.maximum(weights[i], 0)
        N /= N.sum()
        found.append((tris[i], N))
    return found


def transfer_pressure(surface, case):
    s = PressureSurface.model_validate(
        surface.model_dump() if isinstance(surface, PressureSurface) else surface
    )
    c = StructuralCase.model_validate(
        case.model_dump() if isinstance(case, StructuralCase) else case
    )
    if c.kind != "flat_shell":
        raise CaseError(
            "Pressure transfer targets a flat_shell model in its global XY plane."
        )
    p = np.array(s.points_m) @ np.array(s.rotation).T + np.array(s.translation_m)
    faces = p[np.array(s.triangles)]
    av = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0]) / 2
    areas = np.linalg.norm(av, axis=1)
    edges = np.maximum(
        np.linalg.norm(faces[:, 1] - faces[:, 0], axis=1),
        np.linalg.norm(faces[:, 2] - faces[:, 0], axis=1),
    )
    if np.any(areas <= 1e-12 * edges**2):
        raise CaseError("Degenerate source pressure face.")
    centroids = faces.mean(axis=1)
    if np.max(np.abs(faces[:, :, 2])) > s.max_offset_m + 1e-12:
        raise CaseError("Source surface exceeds its explicit offset limit.")
    forces = -np.array(s.pressure_pa)[:, None] * av
    loads = np.zeros((len(c.nodes), 6))
    target = np.column_stack([c.nodes, np.zeros(len(c.nodes))])
    for centre, F, (ids, N) in zip(
        centroids, forces, _locate(c.nodes, c.triangles, centroids[:, :2])
    ):
        projected = N @ target[ids]
        couple = np.cross(centre - projected, F)
        loads[ids, :3] += N[:, None] * F
        loads[ids, 3:] += N[:, None] * couple
    source_force = forces.sum(axis=0)
    source_moment = np.cross(centroids, forces).sum(axis=0)
    target_force = loads[:, :3].sum(axis=0)
    target_moment = (np.cross(target, loads[:, :3]) + loads[:, 3:]).sum(axis=0)
    fs = max(float(np.linalg.norm(forces, axis=1).sum()), 1e-30)
    span = max(
        float(np.linalg.norm(centroids, axis=1).max()),
        float(np.ptp(target, axis=0).max()),
        1e-12,
    )
    checks = {
        "force_relative": float(np.linalg.norm(source_force - target_force)) / fs,
        "moment_relative": float(np.linalg.norm(source_moment - target_moment))
        / (fs * span),
    }
    if any(v > 1e-10 for v in checks.values()):
        raise CaseError("Pressure transfer failed conservation checks.")
    new = c.model_dump()
    new["loads"] += [
        StructuralLoad(
            node=i, force_n=tuple(v[:3]), moment_nm=tuple(v[3:])
        ).model_dump()
        for i, v in enumerate(loads)
        if np.any(v)
    ]
    audit = {
        "schema_version": "1.0",
        "kind": "one_way_pressure",
        "source": s.model_dump(mode="json"),
        "target_before": c.model_dump(mode="json"),
        "source_sha256": case_digest(s),
        "result_request_sha256": case_digest(StructuralCase.model_validate(new)),
        "source_force_n": source_force.tolist(),
        "target_force_n": target_force.tolist(),
        "source_moment_nm": source_moment.tolist(),
        "target_moment_nm": target_moment.tolist(),
        "checks": checks,
        "mapped_faces": len(forces),
        "source_area_m2": float(areas.sum()),
    }
    return StructuralCase.model_validate(new), audit


def transfer_temperature(thermal_run, case):
    """Interpolate a verified native thermal field to a planar frame's nodes."""
    from .engineering_runs import read_engineering_run

    loaded = read_engineering_run(thermal_run)
    thermal = loaded["request"]
    c = StructuralCase.model_validate(
        case.model_dump() if isinstance(case, StructuralCase) else case
    )
    if loaded["report"]["kind"] != "thermal_run" or c.kind != "frame2d":
        raise CaseError(
            "Temperature transfer requires a verified thermal run and frame2d target."
        )
    return _temperature_transfer(
        thermal, loaded["result"], c, loaded["report"]["files"]["result.json"]
    )


def _temperature_transfer(thermal, result, c, result_sha):
    values = np.asarray(result["temperature_k"])
    temperatures = [
        float(N @ values[ids])
        for ids, N in _locate(
            thermal.mesh.nodes, thermal.mesh.triangles, np.array(c.nodes)
        )
    ]
    data = c.model_dump()
    data.update(
        temperatures_k=temperatures,
        thermal_expansion_per_k=thermal.expansion_per_k,
        reference_temperature_k=thermal.reference_temperature_k,
    )
    request = StructuralCase.model_validate(data)
    audit = {
        "schema_version": "1.0",
        "kind": "one_way_temperature",
        "source_request_sha256": case_digest(thermal),
        "source_result_sha256": result_sha,
        "source_request": thermal.model_dump(mode="json"),
        "source_result": result,
        "target_before": c.model_dump(mode="json"),
        "result_request_sha256": case_digest(request),
        "temperatures_k": temperatures,
        "method": "linear_triangle_barycentric",
        "units": "K",
    }
    return request, audit


def validate_transfer_audit(audit, case):
    """Reproduce saved transfer math, preserving the source field and target input."""
    from .beam_archives import _same
    from .thermal import ThermalCase, validate_thermal_result
    import hashlib, json

    try:
        target = StructuralCase.model_validate(audit["target_before"])
        if audit.get("kind") == "one_way_pressure":
            request, expected = transfer_pressure(audit["source"], target)
        elif audit.get("kind") == "one_way_temperature":
            thermal = ThermalCase.model_validate(audit["source_request"])
            result = audit["source_result"]
            computed = validate_thermal_result(thermal, result)
            if not _same(computed, result, absolute=1e-12) or not all(
                v <= 1e-6 for v in computed["checks"].values()
            ):
                raise ValueError("Invalid source thermal field.")
            # The source manifest hashes file bytes. Path.write_text emits LF
            # on Unix and CRLF on Windows, so reconstruct both exact encodings.
            # Preserve the recorded source hash when reproducing the mapping;
            # an audit must never silently replace its original file identity.
            serialized = (json.dumps(result, indent=2, allow_nan=False) + "\n").encode(
                "utf-8"
            )
            source_hashes = {
                hashlib.sha256(raw).hexdigest()
                for raw in (serialized, serialized.replace(b"\n", b"\r\n"))
            }
            sha = audit["source_result_sha256"]
            if not isinstance(sha, str) or sha not in source_hashes:
                raise ValueError(
                    "Source thermal result checksum does not match its recorded file encoding."
                )
            request, expected = _temperature_transfer(thermal, result, target, sha)
        else:
            raise ValueError("Unknown transfer kind.")
        if case_digest(request) != case_digest(case) or not _same(
            expected, audit, absolute=1e-12
        ):
            raise ValueError("Transfer audit does not match the model.")
    except (ValueError, KeyError, TypeError) as exc:
        raise CaseError("Invalid or stale transfer audit: " + str(exc)) from exc
    return audit
