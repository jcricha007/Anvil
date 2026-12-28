"""Native forced-response sampling studies with immutable, replayable evidence.

Only time spacing changes. Piecewise-linear loading, mesh, retained modes and
material stay fixed. The final refinement pair tests coincident fields and
sampled peaks; it does not bound an unobserved between-sample peak.
"""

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


def _refined_response(response, refinement):
    data = response.model_dump()
    factors = response.load_factors
    # Integer index interpolation retains every original knot exactly and does
    # not move a corner in the loading when floating-point times round.
    data["load_factors"] = [
        a if j == 0 else a + (b - a) * (j / refinement)
        for a, b in zip(factors, factors[1:])
        for j in range(refinement)
    ] + [factors[-1]]
    data["dt_s"] = response.dt_s / refinement
    return ForcedDynamicsRequest.model_validate(data)


class ForcedTimeStudy(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["forced_time_study"] = "forced_time_study"
    response: ForcedDynamicsRequest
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
            raise ValueError("Time studies require refinement factors [1, 2, 4].")
        # Fail before any native run if a finer level exceeds existing budgets.
        for refinement in self.refinement_factors:
            _refined_response(self.response, refinement)
        return self


def default_forced_time_study():
    response = default_forced_request()
    data = response.model_dump()
    original = np.asarray(data["load_factors"])
    if (len(original) - 1) % 2:
        raise CaseError("Default load history cannot be coarsened without losing its endpoint.")
    data["dt_s"] *= 2
    data["load_factors"] = original[::2].tolist()
    coarse = ForcedDynamicsRequest.model_validate(data)
    restored = _refined_response(coarse, 2)
    if not np.allclose(restored.load_factors, original, rtol=0, atol=1e-14):
        raise CaseError("Default coarsening would change the piecewise-linear load history.")
    return ForcedTimeStudy(response=coarse)


def time_study_request(plan, refinement):
    plan = ForcedTimeStudy.model_validate(plan.model_dump() if isinstance(plan, ForcedTimeStudy) else plan)
    if isinstance(refinement, bool) or not isinstance(refinement, int) or refinement not in plan.refinement_factors:
        raise CaseError("Choose a declared time-study refinement factor.")
    return _refined_response(plan.response, refinement)


def _frames(child, request):
    frames = child["result"]["frames"]
    n = len(request.load_factors) - 1
    if len(frames) != n:
        raise CaseError("Time-study child has an incomplete frame history.")
    for i, frame in enumerate(frames, 1):
        if frame["step"] != i or not np.isclose(frame["time_s"], i * request.dt_s, rtol=1e-10, atol=1e-14):
            raise CaseError("Time-study child timestamps do not match its request.")
    return frames


def _comparison(error, scale, absolute, relative):
    allowed = absolute + relative * scale
    return dict(error=float(error), scale=float(scale), allowed=float(allowed),
                relative=float(error / max(scale, absolute)), passed=bool(error <= allowed))


def derive_time_study(root, plan, report):
    root = Path(root)
    records = report.get("records")
    if (not isinstance(records, list) or len(records) != 3
            or any(not isinstance(p, str) or not re.fullmatch(r"solves/forced-dynamics-[A-Za-z0-9_.-]+", p) for p in records)
            or len(set(records)) != 3):
        raise CaseError("A time-resolution study needs three distinct native runs.")
    if not (root / "solves").is_dir() or {p.relative_to(root).as_posix() for p in (root / "solves").iterdir()} != set(records):
        raise CaseError("Unaccounted time-resolution study child.")
    rows, results, identities = [], [], set()
    for refinement, name in zip(plan.refinement_factors, records):
        child = read_forced_run(root / name)
        expected = _refined_response(plan.response, refinement)
        if child["request"] != expected:
            raise CaseError("Time-study child differs in mesh, modes, load history, damping, material or time spacing.")
        identities.add(child["report"]["executable_sha256"])
        frames = _frames(child, expected)
        results.append(frames)
        rows.append(dict(
            refinement=refinement, dt_s=expected.dt_s, samples=len(frames),
            run_directory=name, request_sha256=case_digest(expected),
            peak_sample_displacement_m=float(max(np.linalg.norm(f["displacement_m"], axis=1).max() for f in frames)),
            peak_sample_ip_von_mises_pa=float(max(np.max(f["ip_von_mises_pa"]) for f in frames)),
        ))
    if len(identities) != 1:
        raise CaseError("Time-resolution study requires one solver executable identity.")
    changes = []
    for i, (coarse, fine) in enumerate(zip(results, results[1:])):
        ratio = plan.refinement_factors[i + 1] // plan.refinement_factors[i]
        aligned = fine[ratio - 1::ratio]
        if len(aligned) != len(coarse):
            raise CaseError("Time-study coincident frame counts differ.")
        measures = {}
        for key, field, absolute, relative in [
            ("coincident_displacement", "displacement_m", plan.displacement_absolute_limit_m, plan.displacement_relative_limit),
            ("coincident_stress", "ip_stress_pa", plan.stress_absolute_limit_pa, plan.stress_relative_limit),
        ]:
            error, scale = 0.0, 0.0
            for a, b in zip(coarse, aligned):
                x, y = np.asarray(a[field]), np.asarray(b[field])
                if x.shape != y.shape or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
                    raise CaseError("Time-study fields have inconsistent shape or nonfinite values.")
                error = max(error, float(np.max(abs(x - y))))
                scale = max(scale, float(np.max(abs(x))), float(np.max(abs(y))))
            measures[key] = _comparison(error, scale, absolute, relative)
        for key, field, absolute, relative in [
            ("peak_displacement", "peak_sample_displacement_m", plan.displacement_absolute_limit_m, plan.displacement_relative_limit),
            ("peak_von_mises", "peak_sample_ip_von_mises_pa", plan.stress_absolute_limit_pa, plan.stress_relative_limit),
        ]:
            a, b = rows[i][field], rows[i + 1][field]
            measures[key] = _comparison(abs(a - b), max(abs(a), abs(b)), absolute, relative)
        changes.append(dict(from_refinement=rows[i]["refinement"], to_refinement=rows[i + 1]["refinement"],
                            **measures, criteria_met=all(m["passed"] for m in measures.values())))
    return dict(
        rows=rows, changes=changes, criteria_met=changes[-1]["criteria_met"],
        executable_sha256=next(iter(identities)),
        criterion_pair=[2, 4],
        scope="Final 2x-to-4x pair: all displacement/stress components at coincident times and sampled displacement/von-Mises peaks. Same mesh, retained modes and piecewise-linear force history. No mesh/modal convergence, physical validation or bound on between-sample peaks is established.",
    )


def run_forced_time_study(plan, root="runs", *, executable=None, cancel_event=None):
    plan = ForcedTimeStudy.model_validate(plan.model_dump() if isinstance(plan, ForcedTimeStudy) else plan)
    folder = new_run(plan, root, "forced-time-study")
    report = dict(schema_version="1.0", kind="forced_time_study_run", request_sha256=case_digest(plan),
                  records=[], status="failed", passed=False)
    try:
        for refinement in plan.refinement_factors:
            if cancel_event is not None and cancel_event.is_set():
                raise CaseError("Time-resolution study cancelled.")
            child = solve_forced_dynamics(_refined_response(plan.response, refinement), folder / "solves",
                                          executable=executable, cancel_event=cancel_event)
            report["records"].append(child.relative_to(folder).as_posix())
            check_study_budget(folder)
        if cancel_event is not None and cancel_event.is_set():
            raise CaseError("Time-resolution study cancelled.")
        report["results"] = derive_time_study(folder, plan, report)
        report["passed"] = report["results"]["criteria_met"]
        report["status"] = "criteria_met" if report["passed"] else "criteria_not_met"
        return folder
    except Exception as exc:
        report.update(error=str(exc), status="cancelled" if cancel_event is not None and cancel_event.is_set() else "failed", passed=False)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def read_forced_time_study(directory, *, expected_report=None):
    root, report = dynamics_inventory(directory, maximum=1000)
    if (report.get("kind") != "forced_time_study_run" or report.get("schema_version") != "1.0"
            or report.get("status") not in ("criteria_met", "criteria_not_met")
            or "error" in report or report.get("linked_artifacts") != []):
        raise CaseError("Only complete native time-resolution studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Time-resolution archive changed since review; reopen it.")
    plan = ForcedTimeStudy.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(plan):
        raise CaseError("Time-resolution study request digest mismatch.")
    result = derive_time_study(root, plan, report)
    if (not _same(report.get("results"), result, absolute=1e-12)
            or report.get("passed") is not result["criteria_met"]
            or (report["status"] == "criteria_met") != result["criteria_met"]):
        raise CaseError("Time-resolution study results/status do not reproduce.")
    return dict(directory=root, request=plan, result=result, report=report)


def export_forced_time_csv(directory, output, *, expected_report=None):
    loaded = read_forced_time_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".csv":
        raise CaseError("Choose a new CSV outside the source study.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".forced-time-study-" + uuid4().hex + ".csv")
    keys = ["coincident_displacement", "coincident_stress", "peak_displacement", "peak_von_mises"]
    fields = ["refinement", "dt_s", "samples", "run_directory", "request_sha256", "peak_sample_displacement_m", "peak_sample_ip_von_mises_pa"]
    try:
        with stage.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(fields + ["study_request_sha256", "executable_sha256"]
                            + [key + suffix for key in keys for suffix in ("_error", "_allowed", "_passed")]
                            + ["criteria_met"])
            for i, row in enumerate(loaded["result"]["rows"]):
                change = loaded["result"]["changes"][i - 1] if i else {}
                writer.writerow([row[key] for key in fields]
                                + [loaded["report"]["request_sha256"], loaded["result"]["executable_sha256"]]
                                + [change.get(key, {}).get(field, "") for key in keys for field in ("error", "allowed", "passed")]
                                + [loaded["result"]["criteria_met"]])
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
