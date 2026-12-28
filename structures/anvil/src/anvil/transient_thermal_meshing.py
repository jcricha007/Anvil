"""Prepared conforming bars for transient conduction; isolated Gmsh execution."""

import shutil
import sys
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, CaseError
from .transient_thermal import History, TransientBoundary, TransientThermalCase
from .assemblies import BondedInterface
from .assembly_meshing import fragmented_bar_mesh
from .solids import GAUSS, shape
from .solid_meshing import _mesh_workspace
from .io import case_digest, read_utf8_text, write_json_record
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, NativeCheckError


class TransientSegment(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    length_m: FiniteFloat = Field(gt=1e-5, le=100)
    conductivity_w_mk: FiniteFloat = Field(gt=0, le=1e6)
    density_kg_m3: FiniteFloat = Field(gt=0, le=1e6)
    specific_heat_j_kgk: FiniteFloat = Field(gt=0, le=1e7)
    heat_source_w_m3: History


class TransientBarRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["transient_thermal_bar"] = "transient_thermal_bar"
    segments: list[TransientSegment] = Field(min_length=1, max_length=8)
    width_m: FiniteFloat = Field(gt=1e-5, le=100)
    height_m: FiniteFloat = Field(gt=1e-5, le=100)
    mesh_size_m: FiniteFloat = Field(ge=1e-6, le=100)
    boundaries: list[TransientBoundary] = Field(default_factory=list, max_length=6)
    time_points_s: list[FiniteFloat] = Field(min_length=2, max_length=81)
    initial_temperature_k: FiniteFloat = Field(ge=0, le=10000)
    integration: Literal["backward_euler"] = "backward_euler"
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def valid(self):
        lengths = [s.length_m for s in self.segments]
        length = sum(lengths)
        dims = [*lengths, self.width_m, self.height_m]
        if (
            length > 100
            or max(dims) / min(dims) > 500
            or length * self.width_m * self.height_m / self.mesh_size_m**3 > 3500
        ):
            raise ValueError("Transient bar geometry/mesh budget exceeded.")
        if len({s.name for s in self.segments}) != len(self.segments):
            raise ValueError("Transient segment names must be unique.")
        times = np.array(self.time_points_s)
        if times[0] != 0 or times[-1] > 1e9 or np.min(np.diff(times)) < 1e-8:
            raise ValueError(
                "Use increasing times from 0 and positive bounded timesteps."
            )
        if any(
            len(s.heat_source_w_m3) != len(times)
            or max(abs(v) for v in s.heat_source_w_m3) > 1e12
            for s in self.segments
        ):
            raise ValueError("Every segment needs a bounded source at each time point.")
        from .transient_thermal import history_field

        for bc in self.boundaries:
            values = getattr(bc, history_field(bc))
            if len(values) != len(times):
                raise ValueError("Every boundary needs a value at each time point.")
            if bc.kind == "heat_flux":
                if max(abs(v) for v in values) > 1e12:
                    raise ValueError("Heat flux exceeds the limit.")
            elif min(values) < 0 or max(values) > 10000:
                raise ValueError("Temperatures must be within 0–10000 Kelvin.")
            if bc.kind == "temperature" and values[0] != self.initial_temperature_k:
                raise ValueError(
                    "Initial prescribed temperature must equal the uniform initial temperature."
                )
            if bc.region not in {"xmin", "xmax", "ymin", "ymax", "zmin", "zmax"}:
                raise ValueError("Choose a named exterior bar face.")
            if (
                len(self.segments) > 1
                and bc.kind == "temperature"
                and bc.region not in {"xmin", "xmax"}
            ):
                raise ValueError(
                    "Multibody prescribed temperatures are supported only on end faces."
                )
        if len({b.region for b in self.boundaries}) != len(self.boundaries):
            raise ValueError("Assign each bar face only once.")
        return self


def transient_bar_case(r, mesh, groups):
    return TransientThermalCase(
        name="Transient thermal bar",
        mesh=mesh,
        bodies=[
            dict(**s.model_dump(exclude={"length_m"}), elements=ids)
            for s, ids in zip(r.segments, groups)
        ],
        interfaces=[
            BondedInterface(name=f"interface_{i + 1}", body_a=a.name, body_b=b.name)
            for i, (a, b) in enumerate(zip(r.segments, r.segments[1:]))
        ],
        boundaries=r.boundaries,
        time_points_s=r.time_points_s,
        initial_temperature_k=r.initial_temperature_k,
        integration=r.integration,
        timeout_s=r.timeout_s,
    )


def validate_transient_bar_case(request, case):
    r = TransientBarRequest.validated(request)
    if (
        case.mesh.provenance.get("recipe_sha256") != case_digest(r)
        or case.mesh.provenance.get("recipe") != r.model_dump(mode="json")
        or case.mesh.provenance.get("gmsh_version") != "4.15.2"
        or len(case.bodies) != len(r.segments)
        or transient_bar_case(r, case.mesh, [b.elements for b in case.bodies]) != case
    ):
        raise CaseError(
            "Transient mesh/body/history binding differs from the requested recipe."
        )
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    left = 0.0
    for body, segment in zip(case.bodies, r.segments):
        points = x[t[body.elements]]
        bounds = [points.min(axis=(0, 1)), points.max(axis=(0, 1))]
        if not np.allclose(
            bounds,
            [[left, 0, 0], [left + segment.length_m, r.width_m, r.height_m]],
            rtol=0,
            atol=np.ptp(x, axis=0).max() * 1e-8,
        ):
            raise CaseError("Transient bar body bounds differ from the recipe.")
        volume = sum(
            np.linalg.det(np.einsum("eni,nj->eij", points, shape(l)[1])).sum() / 24
            for l in GAUSS
        )
        if abs(volume / (segment.length_m * r.width_m * r.height_m) - 1) > 1e-8:
            raise CaseError("Transient bar volume differs from its box geometry.")
        left += segment.length_m
    return case


def mesh_transient_bar(request, root="runs", *, cancel_event=None):
    r = TransientBarRequest.validated(request)
    folder = new_run(r, root, "transient-thermal-mesh")
    report = dict(
        kind="transient_thermal_bar_mesh", passed=False, request_sha256=case_digest(r)
    )
    try:
        with _mesh_workspace(folder, report) as execution:
            if execution != folder:
                shutil.copyfile(folder / "request.json", execution / "request.json")
            _execute(
                [
                    sys.executable,
                    "-m",
                    "anvil.transient_thermal_meshing",
                    str(execution),
                ],
                execution,
                r.timeout_s,
                "mesh",
                solver_name="Gmsh",
                cancel_event=cancel_event,
            )
        case = TransientThermalCase.model_validate_json(
            read_utf8_text(folder / "case.json")
        )
        validate_transient_bar_case(r, case)
        report.update(
            passed=True,
            case_sha256=case_digest(case),
            nodes=len(case.mesh.nodes),
            elements=len(case.mesh.tetrahedra),
        )
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def run_transient_bar(request, root="runs", *, executable=None, cancel_event=None):
    from .transient_thermal_native import solve_transient_thermal

    mesh = mesh_transient_bar(request, root, cancel_event=cancel_event)
    case = TransientThermalCase.model_validate_json(read_utf8_text(mesh / "case.json"))
    return solve_transient_thermal(
        case, root, executable=executable, cancel_event=cancel_event
    )


def default_transient_bar():
    times = list(np.linspace(0, 200, 11))
    source = [0, 2e5, 2e5, 2e5, 0, 0, 0, 0, 0, 0, 0]
    return TransientBarRequest(
        segments=[
            TransientSegment(
                name="left",
                length_m=0.02,
                conductivity_w_mk=20,
                density_kg_m3=2700,
                specific_heat_j_kgk=900,
                heat_source_w_m3=source,
            ),
            TransientSegment(
                name="right",
                length_m=0.02,
                conductivity_w_mk=5,
                density_kg_m3=7800,
                specific_heat_j_kgk=500,
                heat_source_w_m3=[0] * len(times),
            ),
        ],
        width_m=0.01,
        height_m=0.01,
        mesh_size_m=0.008,
        time_points_s=times,
        initial_temperature_k=300,
        boundaries=[
            dict(
                kind="convection",
                region="xmax",
                coefficient_w_m2k=500,
                ambient_temperature_k=[300] * len(times),
            )
        ],
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    r = TransientBarRequest.model_validate_json(read_utf8_text(folder / "request.json"))
    mesh, groups = fragmented_bar_mesh(r)
    write_json_record(
        validate_transient_bar_case(r, transient_bar_case(r, mesh, groups)),
        folder / "case.json",
    )
