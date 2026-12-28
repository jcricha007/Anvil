"""Bounded nonlinear mesh/increment studies using the existing native solver.

The monitor is the load-weighted displacement on the same physical end face.
Only the final full-load state is compared; no interpolation between load paths.
"""

from typing import Annotated, Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, Material, CaseError
from .solids import SolidGeometry, solid_preset, GAUSS, shape
from .solid_nonlinear import SolidNonlinearRequest, PlasticPoint, validate_plastic_curve, solve_nonlinear
from .solid_meshing import mesh_solid
from .nonlinear_archives import read_nonlinear_run
from .solid_studies import end_displacement
from .engineering_runs import new_run
from .io import case_digest
from .calculix import calculix_executable
from .mystran_native import NativeCheckError


class NonlinearStudyRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["nonlinear_study"] = "nonlinear_study"
    geometry: SolidGeometry
    material: Material = Field(default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.3))
    mode: Literal["tension", "cantilever"] = "tension"
    force_n: FiniteFloat = 1000.0
    plastic_curve: list[PlasticPoint] = Field(default_factory=list, max_length=100)
    mesh_levels: StrictInt = Field(default=3, ge=3, le=5)
    mesh_ratio: FiniteFloat = Field(default=1.5, ge=1.1, le=2)
    increment_caps: list[Annotated[FiniteFloat, Field(gt=0, le=1)]] = Field(
        default_factory=lambda: [0.5, 0.25, 0.125], min_length=3, max_length=5)
    minimum_increment: FiniteFloat = Field(default=1e-6, gt=0, le=1)
    maximum_increments: StrictInt = Field(default=200, ge=1, le=200)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)
    tolerance_relative: FiniteFloat = Field(default=0.02, gt=0, lt=1)
    tolerance_absolute_m: FiniteFloat = Field(default=1e-9, ge=0, le=1)

    @classmethod
    def validated(cls, request):
        return cls.model_validate(request.model_dump() if isinstance(request, cls) else request)

    @model_validator(mode="after")
    def supported(self):
        if self.geometry.shape not in {"box", "cylinder"}:
            raise ValueError("Nonlinear studies currently require generated box or cylinder geometry.")
        if self.force_n == 0 or (self.mode == "tension" and self.force_n < 0):
            raise ValueError("Use a positive tension force or a nonzero signed cantilever force.")
        caps = self.increment_caps
        if any(a <= b for a, b in zip(caps, caps[1:])):
            raise ValueError("Increment caps must strictly decrease from coarse to fine.")
        if self.minimum_increment > caps[-1]:
            raise ValueError("Minimum increment exceeds the finest increment cap.")
        if caps[-1] * self.maximum_increments < 1 - 1e-12:
            raise ValueError("Increment budget cannot reach full load at the finest cap.")
        validate_plastic_curve(self.plastic_curve)
        self.geometry_at(self.mesh_levels - 1)
        return self

    def geometry_at(self, level):
        data = self.geometry.model_dump()
        data["mesh_size_m"] /= self.mesh_ratio ** level
        return SolidGeometry.model_validate(data)


def study_solve_request(request, mesh, cap):
    case = solid_preset(mesh, request.mode, request.force_n)
    case.material = request.material.model_copy(deep=True)
    return SolidNonlinearRequest(
        case=case, plastic_curve=request.plastic_curve,
        initial_increment=cap, maximum_increment=cap,
        minimum_increment=request.minimum_increment,
        maximum_increments=request.maximum_increments, timeout_s=request.timeout_s,
    )


def mesh_metrics(mesh):
    coordinates = np.asarray(mesh.nodes)[np.asarray(mesh.tetrahedra)]
    determinants = np.array([
        np.linalg.det(np.einsum("eni,nj->eij", coordinates, shape(l)[1])) for l in GAUSS
    ])
    return dict(
        nodes=len(mesh.nodes), elements=len(mesh.tetrahedra),
        mesh_volume_m3=float(determinants.sum() / 24),
        minimum_reference_jacobian_m3=float(determinants.min()),
    )


def study_sample(request, loaded):
    case, result = loaded["case"], loaded["result"]
    frame = result["frames"][-1]
    accepted = [row for row in result["convergence_history"] if row["converged"]]
    return dict(
        request_sha256=case_digest(loaded["request"]),
        executable_sha256=loaded["report"]["executable_sha256"],
        load_factor=frame["load_factor"],
        end_displacement_m=end_displacement(case, frame, request.mode),
        max_displacement_m=float(np.linalg.norm(frame["displacement_m"], axis=1).max()),
        max_ip_von_mises_pa=float(np.max(frame["ip_von_mises_pa"])),
        max_equivalent_plastic_strain=float(np.max(frame["ip_equivalent_plastic_strain"])),
        minimum_deformation_jacobian=frame["minimum_deformation_jacobian"],
        accepted_increments=len(accepted),
        maximum_accepted_increment=max(row["increment_size"] for row in accepted),
        cutback_attempts=sum(not row["converged"] for row in result["convergence_history"]),
        **mesh_metrics(case.mesh),
    )


def compare_series(request, rows, kind):
    """Require the last two changes and a real refinement of both resolutions."""
    compared = []
    for i, sample in enumerate(rows):
        row = dict(sample, level=i + 1, change_absolute_m=None, change_relative=None,
                   change_limit_m=None, within_tolerance=None, resolution_increased=None)
        if i:
            previous = rows[i - 1]
            a, b = previous["end_displacement_m"], row["end_displacement_m"]
            scale, delta = max(abs(a), abs(b)), abs(b - a)
            limit = request.tolerance_absolute_m + request.tolerance_relative * scale
            refined = (row["elements"] > previous["elements"] if kind == "mesh" else
                       row["maximum_accepted_increment"] < previous["maximum_accepted_increment"] - 1e-9)
            row.update(change_absolute_m=delta, change_relative=delta / scale if scale else 0.0,
                       change_limit_m=limit, within_tolerance=delta <= limit,
                       resolution_increased=bool(refined))
        compared.append(row)
    met = len(compared) >= 3 and all(
        row["within_tolerance"] and row["resolution_increased"] for row in compared[-2:])
    return dict(levels=compared, criteria_met=bool(met))


def _cancel(event):
    if event is not None and event.is_set():
        raise CaseError("Nonlinear sensitivity study cancelled; completed child diagnostics retained.")


def run_nonlinear_study(request, root="runs", *, executable=None, cancel_event=None):
    from .nonlinear_study_archives import (
        seal_study, check_study_budget, derive_study, read_study_mesh,
    )
    from . import __version__

    r = NonlinearStudyRequest.validated(request)
    folder = new_run(r, root, "nonlinear-study")
    report = dict(schema_version="1.0", kind="nonlinear_study_run",
                  application_version=__version__, request_sha256=case_digest(r),
                  completed=False, passed=False, status="failed",
                  mesh_records=[], increment_records=[])
    try:
        _cancel(cancel_event)
        binary = calculix_executable(executable)
        mesh = None
        for level in range(r.mesh_levels):
            _cancel(cancel_event)
            geometry = r.geometry_at(level)
            path = mesh_solid(geometry, folder / "meshes", timeout_s=r.timeout_s,
                              cancel_event=cancel_event)
            check_study_budget(folder)
            mesh_path = path.relative_to(folder).as_posix()
            mesh = read_study_mesh(folder, mesh_path, geometry)
            _cancel(cancel_event)
            solve_request = study_solve_request(r, mesh, r.increment_caps[-1])
            run = solve_nonlinear(solve_request, folder / "solves", executable=binary,
                                  cancel_event=cancel_event)
            check_study_budget(folder)
            loaded = read_nonlinear_run(run)
            if case_digest(loaded["request"]) != case_digest(solve_request):
                raise CaseError("Native study run differs from the submitted request.")
            del loaded
            report["mesh_records"].append(dict(mesh_directory=mesh_path,
                                               run_directory=run.relative_to(folder).as_posix()))
        for cap in r.increment_caps[:-1]:
            _cancel(cancel_event)
            solve_request = study_solve_request(r, mesh, cap)
            run = solve_nonlinear(solve_request, folder / "solves", executable=binary,
                                  cancel_event=cancel_event)
            check_study_budget(folder)
            loaded = read_nonlinear_run(run)
            if case_digest(loaded["request"]) != case_digest(solve_request):
                raise CaseError("Native study run differs from the submitted request.")
            del loaded
            report["increment_records"].append(dict(run_directory=run.relative_to(folder).as_posix()))
        report["increment_records"].append(dict(run_directory=report["mesh_records"][-1]["run_directory"]))
        _cancel(cancel_event)
        results = derive_study(folder, r, report)
        _cancel(cancel_event)
        report.update(results=results, completed=True, passed=results["criteria_met"],
                      status="criteria_met" if results["criteria_met"] else "criteria_not_met")
    except Exception as exc:
        report.update(error=str(exc), status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed")
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)
    return folder, report
