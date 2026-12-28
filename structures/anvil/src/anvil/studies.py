"""Uniform plate mesh studies with preserved geometry, supports and total load."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .backends.base import SolverBackend
from .cases import PlateDefinition, mesh_fits
from .models import AnalysisCase, AnalysisResult, Record, CaseError, SolveError
from .reporting import summarize_result
from .service import solve_case
from .study_solver import upgrade_study_request, prepare_study_backend, check_study_result_backend, check_study_report_backend

Metric = Literal["tip_displacement_m", "max_displacement_m", "max_abs_ux_m", "max_abs_uy_m", "strain_energy_j"]
METRIC_LABELS = {"tip_displacement_m": "Tip displacement", "max_displacement_m": "Max displacement magnitude",
                 "max_abs_ux_m": "Max |ux|", "max_abs_uy_m": "Max |uy|", "strain_energy_j": "Strain energy"}


class StudyRequest(Record):
    schema_version: Literal["1.1"] = "1.1"
    backend: str = Field(default="solidspy", min_length=1)

    @model_validator(mode="before")
    @classmethod
    def upgrade_legacy(cls, data):
        return upgrade_study_request(data)

    name: str = Field(default="Plate mesh convergence", min_length=1)
    plate: PlateDefinition = Field(default_factory=PlateDefinition)
    metric: Metric = "tip_displacement_m"
    tolerance_relative: FiniteFloat = Field(default=0.01, gt=0, le=0.2)
    max_levels: StrictInt = Field(default=4, ge=3, le=8)
    support_exclusion_distance_m: FiniteFloat = Field(default=0.01, ge=0)


class StudyLevel(Record):
    level: int
    nx: int
    ny: int
    nodes: int
    elements: int
    backend: str = Field(min_length=1)
    backend_version: str = Field(min_length=1)
    case_sha256: str
    tip_displacement_m: FiniteFloat
    max_displacement_m: FiniteFloat
    max_abs_ux_m: FiniteFloat
    max_abs_uy_m: FiniteFloat
    strain_energy_j: FiniteFloat
    global_max_von_mises_pa: FiniteFloat
    away_from_supports_max_von_mises_pa: FiniteFloat | None
    global_peak_in_support_band: bool
    global_peak_centroid_m: tuple[FiniteFloat, FiniteFloat]
    metric_change_relative: FiniteFloat | None
    force_balance_relative: FiniteFloat
    moment_balance_relative: FiniteFloat


class StudyResult(Record):
    schema_version: Literal["1.1"] = "1.1"
    application_version: str = "0.14.0"
    request: StudyRequest
    stop_reason: Literal["tolerance_met", "level_limit", "mesh_limit", "cancelled", "solver_failed"]
    failure: str | None = None
    failed_level: StrictInt | None = Field(default=None, ge=1)
    levels: list[StudyLevel]
    warnings: list[str]

    @model_validator(mode="after")
    def check_stopping_claim(self):
        check_study_report_backend(self.request, self.levels, self.stop_reason, self.failure, self.failed_level)
        if len(self.levels) > self.request.max_levels:
            raise ValueError("Study exceeds the requested level count.")
        if self.stop_reason == "tolerance_met" and (len(self.levels) < 3 or
            self.levels[-1].metric_change_relative is None or
            self.levels[-1].metric_change_relative > self.request.tolerance_relative):
            raise ValueError("Tolerance claim requires at least three levels and a qualifying final change.")
        if self.stop_reason == "level_limit" and len(self.levels) != self.request.max_levels:
            raise ValueError("Level limit requires every requested level to be completed.")
        if self.stop_reason == "mesh_limit":
            n = len(self.levels)
            if mesh_fits(self.request.plate.nx*2**n, self.request.plate.ny*2**n):
                raise ValueError("Mesh limit requires the next mesh to exceed the resource budget.")
        return self


@dataclass
class StudyRun:
    """Complete in-memory study plus all cases/results needed for its archive."""

    report: StudyResult
    cases: list[AnalysisCase] = field(default_factory=list)
    results: list[AnalysisResult] = field(default_factory=list)


def relative_change(current: float, previous: float) -> float:
    scale = max(abs(current), abs(previous))
    return abs(current - previous)/scale if scale else 0.0


def make_study_level(request: StudyRequest, index: int, case: AnalysisCase,
                      result: AnalysisResult, previous: StudyLevel | None) -> StudyLevel:
    summary = summarize_result(case, result, support_exclusion_distance_m=request.support_exclusion_distance_m)
    nx, ny = request.plate.nx*2**index, request.plate.ny*2**index
    # Work-conjugate mean of the consistently loaded end edge, including for P=0.
    ids = [j*(nx + 1) + nx for j in range(ny + 1)]
    weights = np.ones(ny + 1)
    weights[[0, -1]] = 0.5
    component = 1 if request.plate.mode == "cantilever" else 0
    tip = float(np.average(np.asarray(result.displacement_m)[ids, component], weights=weights))
    values = dict(tip_displacement_m=tip, max_displacement_m=summary.max_displacement_m,
                  max_abs_ux_m=summary.max_abs_ux_m, max_abs_uy_m=summary.max_abs_uy_m,
                  strain_energy_j=result.strain_energy_j)
    change = relative_change(values[request.metric], getattr(previous, request.metric)) if previous else None
    return StudyLevel(level=index + 1, nx=nx, ny=ny, nodes=len(case.nodes), elements=len(case.triangles),
                      backend=result.backend, backend_version=result.backend_version, case_sha256=result.case_sha256, **values,
                      global_max_von_mises_pa=summary.global_max_von_mises_pa,
                      away_from_supports_max_von_mises_pa=summary.away_from_supports_max_von_mises_pa,
                      global_peak_in_support_band=summary.global_peak_in_support_band,
                      global_peak_centroid_m=summary.global_peak_centroid_m,
                      metric_change_relative=change, force_balance_relative=result.force_balance_relative,
                      moment_balance_relative=result.moment_balance_relative)


def run_mesh_study(request: StudyRequest | dict, *, backend: str | SolverBackend | None = None,
                   progress: Callable[[StudyLevel], None] | None = None,
                   cancelled: Callable[[], bool] | None = None) -> StudyRun:
    request = StudyRequest.model_validate(request.model_dump() if isinstance(request, StudyRequest) else request)
    request, backend = prepare_study_backend(request, backend)
    rows, cases, results = [], [], []
    stop, failure, failed_level = "level_limit", None, None
    for index in range(request.max_levels):
        if cancelled and cancelled():
            stop = "cancelled"
            break
        nx, ny = request.plate.nx*2**index, request.plate.ny*2**index
        if not mesh_fits(nx, ny):
            stop = "mesh_limit"
            break
        plate = PlateDefinition.model_validate(dict(request.plate.model_dump(), nx=nx, ny=ny))
        case = plate.to_case()
        try:
            result = solve_case(case, backend=backend)
            check_study_result_backend(request, result, rows[-1] if rows else None)
            row = make_study_level(request, index, case, result, rows[-1] if rows else None)
        except (SolveError, CaseError, OSError, ImportError) as exc:
            stop, failure, failed_level = "solver_failed", str(exc) or type(exc).__name__, index+1
            break
        rows.append(row)
        cases.append(case)
        results.append(result)
        if progress:
            progress(row.model_copy(deep=True))
        if cancelled and cancelled():
            stop = "cancelled"
            break
        # At least three solves before accepting a successive-mesh criterion.
        if len(rows) >= 3 and row.metric_change_relative <= request.tolerance_relative:
            stop = "tolerance_met"
            break
    notes = ["Tolerance compares the selected metric on the last two meshes after at least three solves; it is not an error bound.",
             "Stress convergence is not certified by a displacement or energy tolerance.",
             "All levels preserve geometry, material, uniform end traction, supports and total force."]
    if rows and getattr(rows[-1], request.metric) == 0:
        notes.append("The monitored metric is zero; this does not establish accuracy of other response components.")
    if stop == "mesh_limit":
        notes.append("Next mesh would exceed 20,000 nodes or 40,000 triangles; stopped before allocation.")
    if stop == "solver_failed":
        notes.append(f"Level {failed_level} failed: {failure}. Completed levels are retained; no convergence is claimed.")
    if stop == "cancelled":
        notes.append("Study cancelled at a solve boundary; completed levels are retained.")
    if len(rows) >= 2 and rows[-1].global_peak_in_support_band:
        growth = relative_change(rows[-1].global_max_von_mises_pa, rows[-2].global_max_von_mises_pa)
        if rows[-1].global_max_von_mises_pa > rows[-2].global_max_von_mises_pa and growth > request.tolerance_relative:
            notes.append("Global peak is increasing in the support band; investigate a mesh-sensitive concentration or singularity.")
    return StudyRun(StudyResult(request=request, stop_reason=stop, failure=failure, failed_level=failed_level, levels=rows, warnings=notes), cases, results)
