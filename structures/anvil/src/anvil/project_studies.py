"""Uniform imported-project studies, independent of desktop or command line."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .backends.base import SolverBackend
from .models import AnalysisCase, AnalysisResult, Record, CaseError, SolveError
from .refinement import RefinementMap, refine_project, refinement_fits
from .regions import MeshProject, build_region_case
from .reporting import summarize_result
from .service import solve_case
from .study_solver import upgrade_study_request, prepare_study_backend, check_study_result_backend, check_study_report_backend
from .studies import relative_change

ProjectMetric = Literal["region_mean_ux_m", "region_mean_uy_m", "max_displacement_m", "max_abs_ux_m", "max_abs_uy_m", "strain_energy_j"]
PROJECT_METRIC_LABELS = {"region_mean_ux_m": "Region mean ux", "region_mean_uy_m": "Region mean uy",
    "max_displacement_m": "Max displacement magnitude", "max_abs_ux_m": "Max |ux|", "max_abs_uy_m": "Max |uy|", "strain_energy_j": "Strain energy"}


class ProjectStudyRequest(Record):
    schema_version: Literal["1.1"] = "1.1"
    backend: str = Field(default="solidspy", min_length=1)

    @model_validator(mode="before")
    @classmethod
    def upgrade_legacy(cls, data):
        return upgrade_study_request(data)

    name: str = Field(default="Imported project mesh convergence", min_length=1)
    project: MeshProject
    metric: ProjectMetric = "strain_energy_j"
    monitor_edge_region: str | None = None
    tolerance_relative: FiniteFloat = Field(default=0.01, gt=0, le=0.2)
    max_levels: StrictInt = Field(default=4, ge=3, le=8)
    support_exclusion_distance_m: FiniteFloat = Field(default=0.01, ge=0)

    @model_validator(mode="after")
    def check_monitor(self):
        if self.metric.startswith("region_mean") and self.monitor_edge_region is None:
            raise ValueError("Region mean displacement requires a named monitor_edge_region.")
        if self.monitor_edge_region is not None and self.monitor_edge_region not in self.project.mesh.edge_regions:
            raise ValueError("Unknown monitor edge region.")
        build_region_case(self.project)
        return self


class ProjectStudyLevel(Record):
    level: StrictInt = Field(ge=1)
    nodes: StrictInt = Field(ge=3)
    elements: StrictInt = Field(ge=1)
    backend: str = Field(min_length=1)
    backend_version: str = Field(min_length=1)
    case_sha256: str
    region_mean_ux_m: FiniteFloat | None
    region_mean_uy_m: FiniteFloat | None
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


class ProjectStudyResult(Record):
    schema_version: Literal["1.1"] = "1.1"
    application_version: str = "0.14.0"
    request: ProjectStudyRequest
    stop_reason: Literal["tolerance_met", "level_limit", "mesh_limit", "cancelled", "solver_failed"]
    failure: str | None = None
    failed_level: StrictInt | None = Field(default=None, ge=1)
    levels: list[ProjectStudyLevel]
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
        # All following meshes have 4*T triangles and N+E nodes. For a
        # conforming TRI3 mesh E_next=2*E+3*T, independent of region choices.
        mesh = self.request.project.mesh
        from .refinement import mesh_edges
        n, t, e = len(mesh.nodes), len(mesh.triangles), len(mesh_edges(mesh))
        for i, row in enumerate(self.levels):
            if row.level != i+1 or row.nodes != n or row.elements != t:
                raise ValueError("Study level counts do not match uniform refinement.")
            value = getattr(row, self.request.metric)
            if value is None:
                raise ValueError("The monitored metric must be available at every level.")
            expected = relative_change(value, getattr(self.levels[i-1], self.request.metric)) if i else None
            if row.metric_change_relative != expected:
                raise ValueError("Study relative changes do not match the monitored values.")
            n, e, t = n+e, 2*e+3*t, 4*t
        if self.stop_reason == "mesh_limit" and n <= 20000 and t <= 40000:
            raise ValueError("Mesh limit requires the next mesh to exceed the resource budget.")
        return self


@dataclass
class ProjectStudyRun:
    report: ProjectStudyResult
    projects: list[MeshProject] = field(default_factory=list)
    cases: list[AnalysisCase] = field(default_factory=list)
    results: list[AnalysisResult] = field(default_factory=list)
    refinements: list[RefinementMap] = field(default_factory=list)


def edge_mean_displacement(project: MeshProject, result: AnalysisResult, region: str):
    edges = np.asarray(project.mesh.edge_regions[region], dtype=int)
    xy, uv = np.asarray(project.mesh.nodes), np.asarray(result.displacement_m)
    lengths = np.linalg.norm(xy[edges[:, 1]] - xy[edges[:, 0]], axis=1)
    return np.sum((uv[edges[:, 0]]/2 + uv[edges[:, 1]]/2)*lengths[:, None], axis=0)/lengths.sum()


def make_project_study_level(request, index, project, case, result, previous):
    summary = summarize_result(case, result, support_exclusion_distance_m=request.support_exclusion_distance_m)
    mean = edge_mean_displacement(project, result, request.monitor_edge_region) if request.monitor_edge_region else [None, None]
    values = dict(region_mean_ux_m=mean[0], region_mean_uy_m=mean[1], max_displacement_m=summary.max_displacement_m,
                  max_abs_ux_m=summary.max_abs_ux_m, max_abs_uy_m=summary.max_abs_uy_m, strain_energy_j=result.strain_energy_j)
    change = relative_change(values[request.metric], getattr(previous, request.metric)) if previous else None
    return ProjectStudyLevel(level=index+1, nodes=len(case.nodes), elements=len(case.triangles),
        backend=result.backend, backend_version=result.backend_version, case_sha256=result.case_sha256, **values, metric_change_relative=change,
        global_max_von_mises_pa=summary.global_max_von_mises_pa,
        away_from_supports_max_von_mises_pa=summary.away_from_supports_max_von_mises_pa,
        global_peak_in_support_band=summary.global_peak_in_support_band,
        global_peak_centroid_m=summary.global_peak_centroid_m,
        force_balance_relative=result.force_balance_relative, moment_balance_relative=result.moment_balance_relative)


def run_project_study(request: ProjectStudyRequest | dict, *, backend: str | SolverBackend | None = None,
        progress: Callable[[ProjectStudyLevel], None] | None = None,
        cancelled: Callable[[], bool] | None = None) -> ProjectStudyRun:
    request = ProjectStudyRequest.model_validate(request.model_dump() if isinstance(request, ProjectStudyRequest) else request)
    request, backend = prepare_study_backend(request, backend)
    project = request.project.model_copy(deep=True)
    rows, projects, cases, results, maps = [], [], [], [], []
    stop, failure, failed_level = "level_limit", None, None
    for index in range(request.max_levels):
        if cancelled and cancelled():
            stop = "cancelled"
            break
        if index:
            if not refinement_fits(project.mesh):
                stop = "mesh_limit"
                break
            project, mapping = refine_project(project)
        case = build_region_case(project)
        try:
            result = solve_case(case, backend=backend)
            check_study_result_backend(request, result, rows[-1] if rows else None)
            row = make_project_study_level(request, index, project, case, result, rows[-1] if rows else None)
        except (SolveError, CaseError, OSError, ImportError) as exc:
            stop, failure, failed_level = "solver_failed", str(exc) or type(exc).__name__, index+1
            break
        if index:
            maps.append(mapping)
        rows.append(row)
        projects.append(project)
        cases.append(case)
        results.append(result)
        if progress:
            progress(row.model_copy(deep=True))
        if cancelled and cancelled():
            stop = "cancelled"
            break
        if len(rows) >= 3 and row.metric_change_relative <= request.tolerance_relative:
            stop = "tolerance_met"
            break
    notes = ["Tolerance compares the selected response on the last two meshes after at least three solves; it is not an error bound or stress certification.",
        "Uniform midpoint refinement preserves straight-sided geometry, material and thickness; edge assignments are reintegrated on child edges.",
        "Node regions retain only original nodes: point forces and discrete node supports are not expanded. Use edge regions for continuous supports.",
        "Uniform refinement preserves triangle angles and does not repair poor initial mesh quality."]
    if any(s.region_kind == "nodes" for s in request.project.setup.supports):
        notes.append("Discrete node supports are present; confirm these are intended point supports rather than an edge constraint.")
    if request.project.setup.point_forces:
        notes.append("Point forces remain at the same physical nodes; local stress may be singular or mesh-sensitive.")
    if rows and getattr(rows[-1], request.metric) == 0:
        notes.append("The monitored metric is zero; this does not establish accuracy of other response components.")
    if len(rows) >= 2 and rows[-1].global_max_von_mises_pa > rows[-2].global_max_von_mises_pa and relative_change(
            rows[-1].global_max_von_mises_pa, rows[-2].global_max_von_mises_pa) > request.tolerance_relative:
        notes.append("Raw peak stress increased on the last mesh; inspect support, load and reentrant-corner concentrations separately from response tolerance.")
    if stop == "mesh_limit":
        notes.append("Next mesh exceeds 20,000 nodes or 40,000 triangles; stopped before child allocation.")
    if stop == "solver_failed":
        notes.append(f"Level {failed_level} failed: {failure}. Completed levels are retained; no convergence is claimed.")
    if stop == "cancelled":
        notes.append("Cancelled at a solve boundary; completed levels are retained.")
    return ProjectStudyRun(ProjectStudyResult(request=request, stop_reason=stop, failure=failure, failed_level=failed_level, levels=rows, warnings=notes), projects, cases, results, maps)
