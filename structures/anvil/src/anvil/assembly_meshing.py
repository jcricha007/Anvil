"""Isolated Gmsh meshing of conforming, serial rectangular bonded bodies."""

import json
import sys
import shutil
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, Material, CaseError
from .assemblies import AssemblyBody, BondedInterface, BondedAssemblyCase
from .solids import SolidMesh, FACES, solid_preset, GAUSS, shape
from .io import case_digest, write_json_record, read_utf8_text
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, NativeCheckError
from .solid_meshing import _mesh_workspace, _check_mesh_budget


class BondedBarSegment(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    length_m: FiniteFloat = Field(gt=1e-5, le=100)
    material: Material


class BondedBarRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["bonded_bar"] = "bonded_bar"
    segments: list[BondedBarSegment] = Field(min_length=2, max_length=8)
    width_m: FiniteFloat = Field(gt=1e-5, le=100)
    height_m: FiniteFloat = Field(gt=1e-5, le=100)
    mesh_size_m: FiniteFloat = Field(ge=1e-6, le=100)
    mode: Literal["tension", "cantilever"] = "tension"
    force_n: FiniteFloat = 1000
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(value.model_dump() if isinstance(value, cls) else value)

    @model_validator(mode="after")
    def valid(self):
        if len({s.name for s in self.segments}) != len(self.segments):
            raise ValueError("Bonded bar segment names must be unique.")
        length = sum(s.length_m for s in self.segments)
        dimensions = [s.length_m for s in self.segments] + [self.width_m, self.height_m]
        if length > 100 or max(dimensions)/min(dimensions) > 500 or length*self.width_m*self.height_m/self.mesh_size_m**3 > 3500:
            raise ValueError("Bonded bar geometry/mesh budget exceeded; increase mesh size.")
        if self.force_n == 0 or (self.mode == "tension" and self.force_n < 0):
            raise ValueError("Use positive tension or a nonzero signed cantilever force.")
        if any(s.material.poisson_ratio > .49 for s in self.segments):
            raise ValueError("Assembly materials require nu <= 0.49.")
        return self


def bar_case(request, mesh, element_groups):
    preset = solid_preset(mesh, request.mode, request.force_n)
    return BondedAssemblyCase(
        name="Bonded bar " + request.mode, mesh=mesh, timeout_s=request.timeout_s,
        bodies=[AssemblyBody(name=s.name, material=s.material, elements=ids)
                for s, ids in zip(request.segments, element_groups)],
        bonds=[BondedInterface(name=f"bond_{i+1}", body_a=a.name, body_b=b.name)
               for i, (a, b) in enumerate(zip(request.segments, request.segments[1:]))],
        supports=preset.supports, forces=preset.forces, surface_loads=preset.surface_loads,
    )


def validate_bar_case(request, case):
    """Bind the generated material, geometry and BCs to the submitted recipe."""
    r = BondedBarRequest.validated(request)
    if (case.mesh.provenance.get("recipe_sha256") != case_digest(r)
            or case.mesh.provenance.get("recipe") != r.model_dump(mode="json")
            or case.mesh.provenance.get("gmsh_version") != "4.15.2"
            or len(case.bodies) != len(r.segments)):
        raise CaseError("Bonded bar provenance differs from the submitted recipe.")
    expected = bar_case(r, case.mesh, [b.elements for b in case.bodies])
    if expected != case:
        raise CaseError("Bonded bar materials, loads, supports or connections differ from the recipe.")
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    left = 0.0
    for body, segment in zip(case.bodies, r.segments):
        points = x[t[body.elements]]
        bounds = np.array([points.min(axis=(0, 1)), points.max(axis=(0, 1))])
        target = [[left, 0, 0], [left + segment.length_m, r.width_m, r.height_m]]
        if not np.allclose(bounds, target, rtol=0, atol=max(sum(s.length_m for s in r.segments), r.width_m, r.height_m)*1e-8):
            raise CaseError("Bonded body bounds differ from the requested geometry.")
        volume = sum(np.linalg.det(np.einsum("eni,nj->eij", points, shape(l)[1])).sum()/24 for l in GAUSS)
        if abs(volume/(segment.length_m*r.width_m*r.height_m)-1) > 1e-8:
            raise CaseError("Bonded body quadrature volume differs from its box geometry.")
        left += segment.length_m
    return case


def mesh_bonded_bar(request, root="runs", *, cancel_event=None):
    r = BondedBarRequest.validated(request)
    folder = new_run(r, root, "assembly-mesh")
    report = dict(kind="bonded_bar_mesh", passed=False, request_sha256=case_digest(r))
    try:
        with _mesh_workspace(folder, report) as execution:
            if execution != folder:
                shutil.copyfile(folder / "request.json", execution / "request.json")
            _execute([sys.executable, "-m", "anvil.assembly_meshing", str(execution)], execution,
                      r.timeout_s, "mesh", solver_name="Gmsh", cancel_event=cancel_event)
        case = BondedAssemblyCase.model_validate_json(read_utf8_text(folder / "case.json"))
        validate_bar_case(r, case)
        report.update(passed=True, case_sha256=case_digest(case),
                      nodes=len(case.mesh.nodes), elements=len(case.mesh.tetrahedra))
        return folder
    except Exception as exc:
        detail = folder / "mesh-error.json"
        reason = read_utf8_text(detail)[:2000] if detail.is_file() and detail.stat().st_size <= 16384 else ""
        report["error"] = str(exc) + (": " + reason if reason else "")
        raise NativeCheckError(report["error"], folder) from exc
    finally:
        seal_run(folder, report)


def run_bonded_bar(request, root="runs", *, executable=None, cancel_event=None):
    from .assemblies import solve_assembly

    folder = mesh_bonded_bar(request, root, cancel_event=cancel_event)
    case = BondedAssemblyCase.model_validate_json(read_utf8_text(folder / "case.json"))
    return solve_assembly(case, root, executable=executable, cancel_event=cancel_event)


def fragmented_bar_mesh(r):
    from importlib.metadata import version

    if version("gmsh") != "4.15.2":
        raise CaseError("Assembly meshing requires gmsh==4.15.2.")
    import gmsh

    gmsh.initialize(["anvil-assembly", "-nopopup"], readConfigFiles=False, run=False)
    try:
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.model.add("assembly")
        boxes, left = [], 0.0
        for segment in r.segments:
            boxes.append((3, gmsh.model.occ.addBox(left, 0, 0, segment.length_m, r.width_m, r.height_m)))
            left += segment.length_m
        mapped = [[boxes[0]]] if len(boxes) == 1 else gmsh.model.occ.fragment(boxes[:1], boxes[1:])[1]
        gmsh.model.occ.synchronize()
        volumes = [[tag for dim, tag in parts if dim == 3] for parts in mapped]
        if any(len(tags) != 1 for tags in volumes) or len({v[0] for v in volumes}) != len(r.segments):
            raise CaseError("Gmsh did not preserve the requested body identities.")
        gmsh.option.setNumber("Mesh.MeshSizeMin", r.mesh_size_m)
        gmsh.option.setNumber("Mesh.MeshSizeMax", r.mesh_size_m)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        gmsh.model.mesh.generate(3)
        _check_mesh_budget(gmsh)
        gmsh.model.mesh.setOrder(2)
        _check_mesh_budget(gmsh, quadratic=True)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        order = np.argsort(tags)
        x = np.asarray(coords).reshape(-1, 3)[order]
        lookup = {int(tag): i for i, tag in enumerate(np.asarray(tags)[order])}
        _, ids, con = gmsh.model.mesh.getElements(3)
        element_order = np.argsort(ids[0])
        element_lookup = {int(tag): i for i, tag in enumerate(np.asarray(ids[0])[element_order])}
        conn = np.asarray(con[0]).reshape(-1, 10)[element_order][:, [0,1,2,3,4,5,6,7,9,8]]
        t = np.array([[lookup[int(n)] for n in row] for row in conn])
        groups = [sorted(element_lookup[int(tag)] for tag in gmsh.model.mesh.getElements(3, vol[0])[1][0])
                  for vol in volumes]
        faces = {}
        for e, row in enumerate(t):
            for f, face in enumerate(FACES, 1):
                faces.setdefault(tuple(sorted(row[list(face[:3])])), []).append((e, f))
        regions = {}
        bounds = np.array([x.min(axis=0), x.max(axis=0)])
        for pairs in faces.values():
            if len(pairs) != 1:
                continue
            e, f = pairs[0]
            points = x[t[e, list(FACES[f-1])]]
            for axis, label in enumerate("xyz"):
                for side, suffix in enumerate(("min", "max")):
                    if np.max(abs(points[:, axis]-bounds[side, axis])) < left*1e-8:
                        regions.setdefault(label+suffix, []).append((e, f))
        mesh = SolidMesh(nodes=x.tolist(), tetrahedra=t.tolist(), face_regions=regions,
                         provenance=dict(gmsh_version=version("gmsh"), recipe=r.model_dump(mode="json"),
                                         recipe_sha256=case_digest(r), gmsh_to_ccx_order=[1,2,3,4,5,6,7,8,10,9]))
        return mesh, groups
    finally:
        gmsh.finalize()


def _generate(folder):
    r = BondedBarRequest.model_validate_json(read_utf8_text(folder / "request.json"))
    mesh, groups = fragmented_bar_mesh(r)
    case = validate_bar_case(r, bar_case(r, mesh, groups))
    write_json_record(case, folder / "case.json")


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        _generate(folder)
    except Exception as exc:
        (folder / "mesh-error.json").write_text(json.dumps(dict(error=str(exc)[:4000])), encoding="utf-8")
        raise
