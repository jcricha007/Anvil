"""Bounded native retained-mode x time-resolution studies and evidence replay."""

import csv
import re
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .beam_archives import _bytes, _same
from .engineering_runs import new_run
from .forced_dynamics import ForcedDynamicsRequest, default_forced_request
from .forced_dynamics_archives import dynamics_inventory, read_forced_run
from .forced_dynamics_native import solve_forced_dynamics
from .io import case_digest
from .models import CaseError, Record
from .mystran_native import NativeCheckError
from .nonlinear_archives import _outside
from .nonlinear_study_archives import check_study_budget, seal_study


from .forced_time_studies import _refined_response, _frames, _comparison, default_forced_time_study


class ForcedJointStudy(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["forced_joint_study"] = "forced_joint_study"
    response: ForcedDynamicsRequest
    mode_counts: list[StrictInt] = Field(default_factory=lambda: [6, 12, 20], min_length=3, max_length=3)
    refinement_factors: list[StrictInt] = Field(
        default_factory=lambda: [1, 2, 4], min_length=3, max_length=3
    )
    displacement_relative_limit: FiniteFloat = Field(default=0.02, gt=0, le=0.5)
    stress_relative_limit: FiniteFloat = Field(default=0.05, gt=0, le=0.5)
    displacement_absolute_limit_m: FiniteFloat = Field(default=1e-10, gt=0, le=1)
    stress_absolute_limit_pa: FiniteFloat = Field(default=1.0, gt=0, le=1e9)

    @model_validator(mode="after")
    def valid(self):
        if self.refinement_factors != [1, 2, 4]:
            raise ValueError("Joint studies require refinement factors [1, 2, 4].")
        if self.mode_counts != sorted(set(self.mode_counts)) or self.response.modes != self.mode_counts[0]:
            raise ValueError("Use three increasing mode counts; response must use the first.")
        # All nine requests, including per-child time, element-frame and modal
        # budgets, must validate before a run folder or a native process exists.
        for count in self.mode_counts:
            data = self.response.model_dump()
            data["modes"] = count
            response = ForcedDynamicsRequest.model_validate(data)
            for refinement in self.refinement_factors:
                _refined_response(response, refinement)
        total = len(self.response.case.mesh.tetrahedra) * (len(self.response.load_factors) - 1) * 21
        if total > 315000:
            raise ValueError("Joint study exceeds 315,000 aggregate element-frames.")
        return self


def default_forced_joint_study():
    return ForcedJointStudy(response=default_forced_time_study().response)


def joint_study_request(plan, modes, refinement):
    plan = ForcedJointStudy.model_validate(plan.model_dump() if isinstance(plan, ForcedJointStudy) else plan)
    if (type(modes) is not int or modes not in plan.mode_counts
            or type(refinement) is not int or refinement not in plan.refinement_factors):
        raise CaseError("Choose declared integer mode and refinement levels.")
    return _child_request(plan, modes, refinement)


def _child_request(plan, modes, refinement):
    """Construct a child only after the complete plan has validated."""
    data = plan.response.model_dump()
    data["modes"] = modes
    return _refined_response(ForcedDynamicsRequest.model_validate(data), refinement)


def _edge(plan, rows, results, a, b, axis):
    left, right = rows[a], rows[b]
    ratio = right["refinement"] // left["refinement"]
    coarse, fine = results[a], results[b][ratio - 1::ratio]
    if len(coarse) != len(fine):
        raise CaseError("Joint-study coincident frame counts differ.")
    measures = {}
    for key, field, absolute, relative in [
        ("coincident_displacement", "displacement_m", plan.displacement_absolute_limit_m, plan.displacement_relative_limit),
        ("coincident_stress", "ip_stress_pa", plan.stress_absolute_limit_pa, plan.stress_relative_limit),
    ]:
        error, scale = 0., 0.
        for x, y in zip(coarse, fine):
            if not np.isclose(x["time_s"], y["time_s"], rtol=1e-10, atol=1e-14):
                raise CaseError("Joint-study compared frames are not coincident.")
            u, v = np.asarray(x[field]), np.asarray(y[field])
            if u.shape != v.shape or not np.all(np.isfinite(u)) or not np.all(np.isfinite(v)):
                raise CaseError("Joint-study fields have inconsistent shape or nonfinite values.")
            error = max(error, float(np.max(abs(u-v))))
            scale = max(scale, float(np.max(abs(u))), float(np.max(abs(v))))
        measures[key] = _comparison(error, scale, absolute, relative)
    for key, field, absolute, relative in [
        ("peak_displacement", "peak_sample_displacement_m", plan.displacement_absolute_limit_m, plan.displacement_relative_limit),
        ("peak_von_mises", "peak_sample_ip_von_mises_pa", plan.stress_absolute_limit_pa, plan.stress_relative_limit),
    ]:
        x, y = left[field], right[field]
        measures[key] = _comparison(abs(x-y), max(abs(x), abs(y)), absolute, relative)
    # Every edge is retained as a diagnostic; all four edges of the final
    # 2x2 corner must pass. Checking only the highest row/column is inadequate.
    required = min(left["mode_index"], right["mode_index"]) >= 1 and min(left["time_index"], right["time_index"]) >= 1
    return dict(axis=axis, from_index=a, to_index=b, required=required,
                **measures, criteria_met=all(m["passed"] for m in measures.values()))


def derive_joint_study(root, plan, report):
    root = Path(root)
    records = report.get("records")
    if (not isinstance(records, list) or len(records) != 9
            or any(not isinstance(p, str) or not re.fullmatch(r"solves/forced-dynamics-[A-Za-z0-9_.-]+", p) for p in records)
            or len(set(records)) != 9):
        raise CaseError("A joint study needs nine distinct native runs in mode-major order.")
    if not (root / "solves").is_dir() or {p.relative_to(root).as_posix() for p in (root / "solves").iterdir()} != set(records):
        raise CaseError("Unaccounted joint-study child.")
    rows, results, identities = [], [], set()
    for i, name in enumerate(records):
        m, t = divmod(i, 3)
        expected = _child_request(plan, plan.mode_counts[m], plan.refinement_factors[t])
        child = read_forced_run(root / name)
        if child["request"] != expected:
            raise CaseError("Joint-study child differs in mesh, modes, load history, damping, material or time spacing.")
        identity = child["report"]["executable_sha256"]
        if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise CaseError("Invalid solver executable identity.")
        identities.add(identity)
        frames = _frames(child, expected)
        # Check every child field, including the coarse-only diagnostic edges.
        for frame in frames:
            for key in ("displacement_m", "ip_stress_pa", "ip_von_mises_pa"):
                values = np.asarray(frame[key])
                if not values.size or not np.all(np.isfinite(values)):
                    raise CaseError("Nonfinite or empty joint-study field.")
        results.append(frames)
        rows.append(dict(mode_index=m, time_index=t, modes=expected.modes,
            refinement=plan.refinement_factors[t], dt_s=expected.dt_s, samples=len(frames),
            run_directory=name, request_sha256=case_digest(expected),
            peak_sample_displacement_m=float(max(np.linalg.norm(f["displacement_m"], axis=1).max() for f in frames)),
            peak_sample_ip_von_mises_pa=float(max(np.max(f["ip_von_mises_pa"]) for f in frames))))
    if len(identities) != 1:
        raise CaseError("Joint study requires one solver executable identity.")
    changes = []
    for m in range(3):
        for t in range(3):
            a = m*3+t
            if t < 2:
                changes.append(_edge(plan, rows, results, a, a+1, "time"))
            if m < 2:
                changes.append(_edge(plan, rows, results, a, a+3, "modes"))
    required = [c for c in changes if c["required"]]
    assert len(required) == 4
    return dict(rows=rows, changes=changes,
        criteria_met=all(c["criteria_met"] for c in required),
        executable_sha256=next(iter(identities)),
        criterion_corner=dict(mode_counts=plan.mode_counts[-2:], refinement_factors=[2, 4]),
        scope="Local joint sensitivity: all four edges of the final 2x2 mode/time corner, all displacement/stress components at coincident times and sampled displacement/von-Mises peaks. Fixed mesh, material, damping and piecewise-linear force history. Not mesh convergence, physical validation, global modal convergence or a guarantee of continuous-time peaks.")


def run_forced_joint_study(plan, root="runs", *, executable=None, cancel_event=None):
    plan = ForcedJointStudy.model_validate(plan.model_dump() if isinstance(plan, ForcedJointStudy) else plan)
    folder = new_run(plan, root, "forced-joint-study")
    report = dict(schema_version="1.0", kind="forced_joint_study_run", request_sha256=case_digest(plan),
                  records=[], status="failed", passed=False)
    try:
        for count, refinement in [(c, f) for c in plan.mode_counts for f in plan.refinement_factors]:
            if cancel_event is not None and cancel_event.is_set():
                raise CaseError("Joint-sensitivity study cancelled.")
            child = solve_forced_dynamics(_child_request(plan, count, refinement), folder / "solves",
                                          executable=executable, cancel_event=cancel_event)
            report["records"].append(child.relative_to(folder).as_posix())
            check_study_budget(folder)
        if cancel_event is not None and cancel_event.is_set():
            raise CaseError("Joint-sensitivity study cancelled.")
        report["results"] = derive_joint_study(folder, plan, report)
        report["passed"] = report["results"]["criteria_met"]
        report["status"] = "criteria_met" if report["passed"] else "criteria_not_met"
        return folder
    except Exception as exc:
        report.update(error=str(exc), status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed", passed=False)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def read_forced_joint_study(directory, *, expected_report=None):
    root, report = dynamics_inventory(directory, maximum=2000)
    if (report.get("kind") != "forced_joint_study_run" or report.get("schema_version") != "1.0"
            or report.get("status") not in ("criteria_met", "criteria_not_met")
            or "error" in report or report.get("linked_artifacts") != []):
        raise CaseError("Only complete native joint-sensitivity studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Joint-sensitivity archive changed since review; reopen it.")
    plan = ForcedJointStudy.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(plan):
        raise CaseError("Joint-sensitivity study request digest mismatch.")
    result = derive_joint_study(root, plan, report)
    if (not _same(report.get("results"), result, absolute=1e-12)
            or report.get("passed") is not result["criteria_met"]
            or (report["status"] == "criteria_met") != result["criteria_met"]):
        raise CaseError("Joint-sensitivity study results/status do not reproduce.")
    return dict(directory=root, request=plan, result=result, report=report)


def export_forced_joint_csv(directory, output, *, expected_report=None):
    loaded = read_forced_joint_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".csv":
        raise CaseError("Choose a new CSV outside the source study.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".forced-joint-study-" + uuid4().hex + ".csv")
    fields = ["mode_index", "time_index", "modes", "refinement", "dt_s", "samples", "run_directory", "request_sha256", "peak_sample_displacement_m", "peak_sample_ip_von_mises_pa"]
    measures = ["coincident_displacement", "coincident_stress", "peak_displacement", "peak_von_mises"]
    edge_fields = [axis + "_" + key + "_" + suffix for axis in ("time", "modes") for key in measures for suffix in ("error", "allowed", "passed")]
    try:
        with stage.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields + ["study_request_sha256", "executable_sha256", "criteria_met", "scope"] + edge_fields)
            for index, row in enumerate(loaded["result"]["rows"]):
                incoming = {edge["axis"]: edge for edge in loaded["result"]["changes"] if edge["to_index"] == index}
                writer.writerow([row[key] for key in fields] + [loaded["report"]["request_sha256"],
                    loaded["result"]["executable_sha256"], loaded["result"]["criteria_met"], loaded["result"]["scope"]]
                    + [incoming.get(axis, {}).get(key, {}).get(suffix, "")
                       for axis in ("time", "modes") for key in measures for suffix in ("error", "allowed", "passed")])
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
