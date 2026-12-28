"""Bounded unloaded cantilever-box modal refinement studies."""

from typing import Literal
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, Material, CaseError
from .solids import SolidGeometry, SolidCase, SolidSupport
from .solid_eigen import SolidEigenRequest, solve_eigen
from .solid_meshing import mesh_solid
from .eigen_archives import read_eigen_run
from .engineering_runs import new_run
from .io import case_digest
from .calculix import calculix_executable
from .mystran_native import NativeCheckError


class ModalStudyRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["modal_study"] = "modal_study"
    geometry: SolidGeometry = Field(
        default_factory=lambda: SolidGeometry(
            length_m=0.5, width_m=0.03, height_m=0.02, mesh_size_m=0.05
        )
    )
    material: Material = Field(
        default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.3)
    )
    density_kg_m3: FiniteFloat = Field(default=2700, gt=0)
    modes: StrictInt = Field(default=4, ge=1, le=18)
    guard_modes: StrictInt = Field(default=2, ge=1, le=6)
    mesh_levels: StrictInt = Field(default=3, ge=3, le=5)
    mesh_ratio: FiniteFloat = Field(default=1.4, ge=1.1, le=2)
    cluster_relative_gap: FiniteFloat = Field(default=0.02, gt=0, le=0.1)
    minimum_correlation: FiniteFloat = Field(default=0.95, ge=0.8, le=1)
    assignment_margin_minimum: FiniteFloat = Field(default=0.05, gt=0, le=1)
    frequency_tolerance_relative: FiniteFloat = Field(default=0.02, gt=0, lt=1)
    mass_fraction_tolerance_absolute: FiniteFloat = Field(default=0.02, gt=0, lt=1)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def supported(self):
        if self.geometry.shape != "box":
            raise ValueError(
                "Modal refinement currently requires a generated box with its xmin face clamped."
            )
        if self.modes + self.guard_modes > 20:
            raise ValueError("Tracked plus guard modes cannot exceed 20.")
        self.geometry_at(self.mesh_levels - 1)
        return self

    def geometry_at(self, level):
        data = self.geometry.model_dump()
        data["mesh_size_m"] /= self.mesh_ratio**level
        return SolidGeometry.model_validate(data)


def study_solve_request(request, mesh):
    case = SolidCase(
        mesh=mesh,
        material=request.material.model_copy(deep=True),
        supports=[SolidSupport(node=i) for i in mesh.region_nodes("xmin")],
    )
    return SolidEigenRequest(
        case=case,
        density_kg_m3=request.density_kg_m3,
        modes=request.modes + request.guard_modes,
        timeout_s=request.timeout_s,
    )


def _cancel(event):
    if event is not None and event.is_set():
        raise CaseError("Modal study cancelled; completed child diagnostics retained.")


def run_modal_study(request, root="runs", *, executable=None, cancel_event=None):
    from .modal_study_archives import derive_modal_study

    # These existing helpers enforce the same bounded, sealed child inventory.
    from .nonlinear_study_archives import (
        seal_study,
        check_study_budget,
        read_study_mesh,
    )
    from . import __version__

    r = ModalStudyRequest.validated(request)
    folder = new_run(r, root, "modal-study")
    report = dict(
        schema_version="1.0",
        kind="modal_study_run",
        application_version=__version__,
        request_sha256=case_digest(r),
        completed=False,
        passed=False,
        status="failed",
        records=[],
    )
    try:
        _cancel(cancel_event)
        binary = calculix_executable(executable)
        for level in range(r.mesh_levels):
            _cancel(cancel_event)
            geometry = r.geometry_at(level)
            path = mesh_solid(
                geometry,
                folder / "meshes",
                timeout_s=r.timeout_s,
                cancel_event=cancel_event,
            )
            check_study_budget(folder)
            name = path.relative_to(folder).as_posix()
            mesh = read_study_mesh(folder, name, geometry)
            _cancel(cancel_event)
            solve_request = study_solve_request(r, mesh)
            run = solve_eigen(
                solve_request,
                folder / "solves",
                executable=binary,
                cancel_event=cancel_event,
            )
            check_study_budget(folder)
            loaded = read_eigen_run(run)
            if case_digest(loaded["request"]) != case_digest(solve_request):
                raise CaseError("Modal study child differs from submitted request.")
            report["records"].append(
                dict(
                    mesh_directory=name,
                    run_directory=run.relative_to(folder).as_posix(),
                )
            )
        _cancel(cancel_event)
        results = derive_modal_study(folder, r, report, cancel_event=cancel_event)
        _cancel(cancel_event)
        report.update(
            results=results,
            completed=True,
            passed=results["criteria_met"],
            status="criteria_met" if results["criteria_met"] else "criteria_not_met",
        )
    except Exception as exc:
        report.update(
            error=str(exc),
            status="cancelled"
            if cancel_event is not None and cancel_event.is_set()
            else "failed",
        )
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)
    return folder, report
