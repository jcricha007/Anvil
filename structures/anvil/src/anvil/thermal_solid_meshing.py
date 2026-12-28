"""Isolated conforming thermal bars; geometry generation shared with assemblies."""

from pathlib import Path
import json
import shutil
import sys
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, CaseError
from .thermal_solids import SolidThermalCase, ThermalSolidBody, ThermalBoundary
from .assemblies import BondedInterface
from .assembly_meshing import fragmented_bar_mesh
from .solids import GAUSS, shape
from .solid_meshing import _mesh_workspace
from .io import case_digest, read_utf8_text, write_json_record
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, NativeCheckError


class ThermalBarSegment(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    length_m: FiniteFloat = Field(gt=1e-5, le=100)
    conductivity_w_mk: FiniteFloat = Field(gt=0, le=1e6)
    heat_source_w_m3: FiniteFloat = Field(default=0, ge=-1e12, le=1e12)


class ThermalBarRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["thermal_bar"] = "thermal_bar"
    segments: list[ThermalBarSegment] = Field(min_length=1, max_length=8)
    width_m: FiniteFloat = Field(gt=1e-5, le=100)
    height_m: FiniteFloat = Field(gt=1e-5, le=100)
    mesh_size_m: FiniteFloat = Field(ge=1e-6, le=100)
    boundaries: list[ThermalBoundary] = Field(min_length=1, max_length=6)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(value.model_dump() if isinstance(value, cls) else value)

    @model_validator(mode="after")
    def valid(self):
        length = sum(s.length_m for s in self.segments)
        dimensions = [s.length_m for s in self.segments] + [self.width_m, self.height_m]
        if (length > 100 or max(dimensions)/min(dimensions) > 500
                or length*self.width_m*self.height_m/self.mesh_size_m**3 > 3500):
            raise ValueError("Thermal bar geometry/mesh budget exceeded; increase mesh size.")
        if len({s.name for s in self.segments}) != len(self.segments):
            raise ValueError("Thermal segment names must be unique.")
        if len({bc.region for bc in self.boundaries}) != len(self.boundaries):
            raise ValueError("Assign each thermal bar face region only once.")
        if any(bc.region not in {"xmin", "xmax", "ymin", "ymax", "zmin", "zmax"} for bc in self.boundaries):
            raise ValueError("Use a named exterior box face for thermal bar boundaries.")
        if not any(bc.kind in {"temperature", "convection"} for bc in self.boundaries):
            raise ValueError("Thermal bars need prescribed temperature or positive convection.")
        if len(self.segments) > 1 and any(bc.kind == "temperature" and bc.region not in {"xmin", "xmax"} for bc in self.boundaries):
            raise ValueError("A multibody thermal bar can prescribe temperature only on its end faces.")
        return self


def thermal_bar_case(request, mesh, groups):
    return SolidThermalCase(name="Thermal bar", mesh=mesh, timeout_s=request.timeout_s,
        bodies=[ThermalSolidBody(name=s.name, conductivity_w_mk=s.conductivity_w_mk,
            heat_source_w_m3=s.heat_source_w_m3, elements=ids) for s, ids in zip(request.segments, groups)],
        interfaces=[BondedInterface(name=f"interface_{i+1}", body_a=a.name, body_b=b.name)
            for i, (a,b) in enumerate(zip(request.segments, request.segments[1:]))], boundaries=request.boundaries)


def validate_thermal_bar_case(request, case):
    r = ThermalBarRequest.validated(request)
    if (case.mesh.provenance.get("recipe_sha256") != case_digest(r)
            or case.mesh.provenance.get("recipe") != r.model_dump(mode="json")
            or case.mesh.provenance.get("gmsh_version") != "4.15.2"
            or len(case.bodies) != len(r.segments)):
        raise CaseError("Thermal bar provenance differs from the submitted request.")
    if thermal_bar_case(r, case.mesh, [b.elements for b in case.bodies]) != case:
        raise CaseError("Thermal body properties, interfaces or boundary conditions differ from the recipe.")
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    left = 0.
    for body, segment in zip(case.bodies, r.segments):
        points = x[t[body.elements]]
        actual = [points.min(axis=(0,1)), points.max(axis=(0,1))]
        expected = [[left,0,0], [left+segment.length_m,r.width_m,r.height_m]]
        if not np.allclose(actual, expected, rtol=0, atol=max(np.ptp(x,axis=0))*1e-8):
            raise CaseError("Thermal body bounds differ from the requested geometry.")
        volume = sum(np.linalg.det(np.einsum("eni,nj->eij", points, shape(l)[1])).sum()/24 for l in GAUSS)
        if abs(volume/(segment.length_m*r.width_m*r.height_m)-1) > 1e-8:
            raise CaseError("Thermal body volume differs from its box geometry.")
        left += segment.length_m
    return case


def mesh_thermal_bar(request, root="runs", *, cancel_event=None):
    r = ThermalBarRequest.validated(request)
    folder = new_run(r, root, "thermal-mesh")
    report = dict(kind="thermal_bar_mesh", passed=False, request_sha256=case_digest(r))
    try:
        with _mesh_workspace(folder, report) as execution:
            if execution != folder:
                shutil.copyfile(folder/"request.json", execution/"request.json")
            _execute([sys.executable,"-m","anvil.thermal_solid_meshing",str(execution)], execution,
                r.timeout_s, "mesh", solver_name="Gmsh", cancel_event=cancel_event)
        case = SolidThermalCase.model_validate_json(read_utf8_text(folder/"case.json"))
        validate_thermal_bar_case(r, case)
        report.update(passed=True, case_sha256=case_digest(case), nodes=len(case.mesh.nodes), elements=len(case.mesh.tetrahedra))
        return folder
    except Exception as exc:
        detail = folder/"mesh-error.json"
        reason = read_utf8_text(detail)[:2000] if detail.is_file() and detail.stat().st_size <= 16384 else ""
        report["error"] = str(exc) + (": "+reason if reason else "")
        raise NativeCheckError(report["error"], folder) from exc
    finally:
        seal_run(folder, report)


def run_thermal_bar(request, root="runs", *, executable=None, cancel_event=None):
    from .thermal_solid_native import solve_thermal_solid

    folder = mesh_thermal_bar(request, root, cancel_event=cancel_event)
    case = SolidThermalCase.model_validate_json(read_utf8_text(folder/"case.json"))
    return solve_thermal_solid(case, root, executable=executable, cancel_event=cancel_event)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        r = ThermalBarRequest.model_validate_json(read_utf8_text(folder/"request.json"))
        mesh, groups = fragmented_bar_mesh(r)
        case = validate_thermal_bar_case(r, thermal_bar_case(r, mesh, groups))
        write_json_record(case, folder/"case.json")
    except Exception as exc:
        (folder/"mesh-error.json").write_text(json.dumps(dict(error=str(exc)[:4000])), encoding="utf-8")
        raise
