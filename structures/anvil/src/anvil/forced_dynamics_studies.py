"""Mode-count sensitivity on an identical mesh, force pattern and time history."""

import csv
import re
from typing import Literal
from uuid import uuid4
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .forced_dynamics import ForcedDynamicsRequest
from .forced_dynamics_native import solve_forced_dynamics
from .forced_dynamics_archives import dynamics_inventory, read_forced_run
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget
from .nonlinear_archives import _outside
from .beam_archives import _bytes, _same
from .io import case_digest
from .mystran_native import NativeCheckError


class ForcedModeStudy(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["forced_mode_study"] = "forced_mode_study"
    response: ForcedDynamicsRequest
    mode_counts: list[StrictInt] = Field(
        default_factory=lambda: [6, 12, 20], min_length=3, max_length=3
    )
    displacement_relative_limit: FiniteFloat = Field(default=0.02, gt=0, le=0.5)
    stress_relative_limit: FiniteFloat = Field(default=0.05, gt=0, le=0.5)

    @model_validator(mode="after")
    def valid(self):
        if (
            self.mode_counts != sorted(set(self.mode_counts))
            or self.response.modes != self.mode_counts[0]
        ):
            raise ValueError(
                "Use three increasing mode counts, with the response using the first count."
            )
        for count in self.mode_counts:
            d = self.response.model_dump()
            d["modes"] = count
            ForcedDynamicsRequest.model_validate(d)
        return self


def derive_mode_study(root, plan, report):
    records = report.get("records")
    if (
        not isinstance(records, list)
        or len(records) != 3
        or any(
            not isinstance(p, str)
            or not re.fullmatch(r"solves/forced-dynamics-[A-Za-z0-9_.-]+", p)
            for p in records
        )
        or len(set(records)) != 3
    ):
        raise CaseError("A mode-count study needs three distinct native runs.")
    if {p.relative_to(root).as_posix() for p in (root / "solves").iterdir()} != set(
        records
    ):
        raise CaseError("Unaccounted mode-count study child.")
    results, rows, identities = [], [], set()
    for count, name in zip(plan.mode_counts, records):
        child = read_forced_run(root / name)
        expected = plan.response.model_dump()
        expected["modes"] = count
        if child["request"] != ForcedDynamicsRequest.model_validate(expected):
            raise CaseError(
                "Mode-count child differs in mesh, load history, damping or material."
            )
        identities.add(child["report"]["executable_sha256"])
        result = child["result"]
        results.append(result)
        rows.append(
            dict(
                modes=count,
                run_directory=name,
                request_sha256=case_digest(child["request"]),
                peak_sample_displacement_m=float(
                    max(
                        np.linalg.norm(f["displacement_m"], axis=1).max()
                        for f in result["frames"]
                    )
                ),
                peak_sample_ip_von_mises_pa=float(
                    max(np.max(f["ip_von_mises_pa"]) for f in result["frames"])
                ),
            )
        )
    if len(identities) != 1:
        raise CaseError("Mode-count study requires one solver executable identity.")
    fine = results[-1]["frames"]
    uscale = max(
        1e-15, max(float(np.max(abs(np.asarray(f["displacement_m"])))) for f in fine)
    )
    sscale = max(
        1e-12, max(float(np.max(abs(np.asarray(f["ip_stress_pa"])))) for f in fine)
    )
    changes = []
    for a, b in zip(results, results[1:]):
        changes.append(
            dict(
                displacement_relative=max(
                    float(
                        np.max(
                            abs(np.asarray(x["displacement_m"]) - y["displacement_m"])
                        )
                    )
                    for x, y in zip(a["frames"], b["frames"])
                )
                / uscale,
                stress_relative=max(
                    float(
                        np.max(abs(np.asarray(x["ip_stress_pa"]) - y["ip_stress_pa"]))
                    )
                    for x, y in zip(a["frames"], b["frames"])
                )
                / sscale,
            )
        )
    met = (
        changes[-1]["displacement_relative"] <= plan.displacement_relative_limit
        and changes[-1]["stress_relative"] <= plan.stress_relative_limit
    )
    return dict(
        rows=rows,
        changes=changes,
        criteria_met=bool(met),
        displacement_scale_m=uscale,
        stress_scale_pa=sscale,
        scope="All nodal displacement and integration-point stress components at every requested sample; same mesh and piecewise-linear loading. Not a mesh/time convergence or between-sample peak certificate.",
    )


def run_forced_mode_study(plan, root="runs", *, executable=None, cancel_event=None):
    plan = ForcedModeStudy.model_validate(
        plan.model_dump() if isinstance(plan, ForcedModeStudy) else plan
    )
    folder = new_run(plan, root, "forced-mode-study")
    report = dict(
        schema_version="1.0",
        kind="forced_mode_study_run",
        request_sha256=case_digest(plan),
        records=[],
        status="failed",
        passed=False,
    )
    try:
        for count in plan.mode_counts:
            if cancel_event is not None and cancel_event.is_set():
                raise CaseError("Mode-count study cancelled.")
            d = plan.response.model_dump()
            d["modes"] = count
            child = solve_forced_dynamics(
                d, folder / "solves", executable=executable, cancel_event=cancel_event
            )
            report["records"].append(child.relative_to(folder).as_posix())
            check_study_budget(folder)
        report["results"] = derive_mode_study(folder, plan, report)
        report["passed"] = report["results"]["criteria_met"]
        report["status"] = "criteria_met" if report["passed"] else "criteria_not_met"
        return folder
    except Exception as exc:
        report.update(
            error=str(exc),
            status="cancelled"
            if cancel_event is not None and cancel_event.is_set()
            else "failed",
            passed=False,
        )
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def read_forced_mode_study(directory, *, expected_report=None):
    root, report = dynamics_inventory(directory, maximum=1000)
    if (
        report.get("kind") != "forced_mode_study_run"
        or report.get("schema_version") != "1.0"
        or report.get("status") not in ("criteria_met", "criteria_not_met")
        or "error" in report
        or report.get("linked_artifacts") != []
    ):
        raise CaseError("Only complete native mode-count studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Mode-count archive changed since review; reopen it.")
    plan = ForcedModeStudy.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(plan):
        raise CaseError("Mode-count study request digest mismatch.")
    result = derive_mode_study(root, plan, report)
    if (
        not _same(report.get("results"), result, absolute=1e-12)
        or report.get("passed") is not result["criteria_met"]
        or (report["status"] == "criteria_met") != result["criteria_met"]
    ):
        raise CaseError("Mode-count study results/status do not reproduce.")
    return dict(directory=root, request=plan, result=result, report=report)


def export_forced_mode_csv(directory, output, *, expected_report=None):
    loaded = read_forced_mode_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".csv":
        raise CaseError("Choose a new CSV outside the source study.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".forced-study-" + uuid4().hex + ".csv")
    try:
        with stage.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "modes",
                    "peak_sample_displacement_m",
                    "peak_sample_ip_von_mises_pa",
                    "displacement_change_from_previous",
                    "stress_change_from_previous",
                    "displacement_relative_limit",
                    "stress_relative_limit",
                    "criteria_met",
                ]
            )
            for i, r in enumerate(loaded["result"]["rows"]):
                change = loaded["result"]["changes"][i - 1] if i else {}
                w.writerow(
                    [
                        r["modes"],
                        r["peak_sample_displacement_m"],
                        r["peak_sample_ip_von_mises_pa"],
                        change.get("displacement_relative", ""),
                        change.get("stress_relative", ""),
                        loaded["request"].displacement_relative_limit,
                        loaded["request"].stress_relative_limit,
                        loaded["result"]["criteria_met"],
                    ]
                )
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
