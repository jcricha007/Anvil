"""Timestep sensitivity on one identical mesh and piecewise-linear load history."""

import csv
import re
from typing import Literal
from uuid import uuid4
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, CaseError
from .transient_thermal import TransientThermalCase, history_field
from .transient_thermal_meshing import (
    TransientBarRequest,
    default_transient_bar,
    mesh_transient_bar,
    validate_transient_bar_case,
)
from .transient_thermal_native import solve_transient_thermal
from .transient_thermal_archives import read_transient_run, verified_inventory
from .nonlinear_study_archives import seal_study, check_study_budget
from .nonlinear_archives import _outside
from .beam_archives import _bytes, _same
from .io import case_digest
from .engineering_runs import new_run
from .mystran_native import NativeCheckError


def default_study_recipe():
    # Sustained localized heating separates temporal conduction error from
    # the right-endpoint integration error of a changing source.
    r = default_transient_bar().model_dump()
    r["segments"][0]["heat_source_w_m3"] = [2e5] * len(r["time_points_s"])
    return TransientBarRequest.model_validate(r)


class TransientThermalStudy(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["transient_thermal_timestep_study"] = (
        "transient_thermal_timestep_study"
    )
    recipe: TransientBarRequest = Field(default_factory=default_study_recipe)
    temperature_limit_k: FiniteFloat = Field(default=0.1, gt=0, le=1000)
    energy_relative_limit: FiniteFloat = Field(default=0.01, gt=0, le=0.5)

    @model_validator(mode="after")
    def valid(self):
        if len(self.recipe.time_points_s) > 21:
            raise ValueError(
                "A three-level timestep study allows at most 20 base steps (80 at finest)."
            )
        return self


def refined_case(case, factor):
    if factor not in (1, 2, 4):
        raise CaseError("Timestep refinement factor must be 1, 2 or 4.")
    d = case.model_dump()
    old = np.array(case.time_points_s)
    new = [0.0]
    for a, b in zip(old[:-1], old[1:]):
        new.extend(np.linspace(a, b, factor + 1)[1:].tolist())
    d["time_points_s"] = new
    for b in d["bodies"]:
        b["heat_source_w_m3"] = np.interp(new, old, b["heat_source_w_m3"]).tolist()
    for b, original in zip(d["boundaries"], case.boundaries):
        key = history_field(original)
        b[key] = np.interp(new, old, b[key]).tolist()
    return TransientThermalCase.model_validate(d)


def derive_timestep_study(root, plan, report):
    mesh_name = report.get("mesh_directory")
    records = report.get("records")
    if not isinstance(mesh_name, str) or not re.fullmatch(
        r"meshes/transient-thermal-mesh-[A-Za-z0-9_.-]+", mesh_name
    ):
        raise CaseError("Invalid transient study mesh path.")
    if (
        not isinstance(records, list)
        or len(records) != 3
        or len(set(records)) != 3
        or any(
            not isinstance(p, str)
            or not re.fullmatch(r"solves/transient-thermal-[A-Za-z0-9_.-]+", p)
            for p in records
        )
    ):
        raise CaseError(
            "A completed timestep study requires three distinct native runs."
        )
    mesh_root, mesh_report = verified_inventory(root / mesh_name)
    base = TransientThermalCase.model_validate_json(_bytes(mesh_root / "case.json"))
    recipe = TransientBarRequest.model_validate_json(_bytes(mesh_root / "request.json"))
    validate_transient_bar_case(plan.recipe, base)
    if (
        recipe != plan.recipe
        or mesh_report.get("kind") != "transient_thermal_bar_mesh"
        or mesh_report.get("passed") is not True
        or mesh_report.get("request_sha256") != case_digest(recipe)
        or mesh_report.get("case_sha256") != case_digest(base)
        or mesh_report.get("nodes") != len(base.mesh.nodes)
        or mesh_report.get("elements") != len(base.mesh.tetrahedra)
    ):
        raise CaseError("Transient study mesh report/recipe mismatch.")
    rows, states, identities = [], [], set()
    for factor, name in zip((1, 2, 4), records):
        loaded = read_transient_run(root / name)
        expected = refined_case(base, factor)
        if loaded["case"] != expected:
            raise CaseError(
                "Timestep study child differs in mesh, properties, initial state or time history."
            )
        identities.add(loaded["report"]["executable_sha256"])
        samples = loaded["result"]["steps"][factor - 1 :: factor]
        if len(samples) != len(base.time_points_s) - 1 or not np.allclose(
            [s["time_s"] for s in samples], base.time_points_s[1:], rtol=0, atol=1e-12
        ):
            raise CaseError(
                "Timestep study samples are not aligned at every base time."
            )
        states.append(samples)
        rows.append(
            dict(
                factor=factor,
                run_directory=name,
                steps=len(loaded["result"]["steps"]),
                max_dt_s=float(max(np.diff(expected.time_points_s))),
                request_sha256=case_digest(expected),
                peak_temperature_k=max(
                    max(s["temperature_k"]) for s in loaded["result"]["steps"]
                ),
                final_energy_change_j=samples[-1]["stored_energy_change_j"],
            )
        )
    if len(identities) != 1:
        raise CaseError(
            "A timestep study requires one native solver executable identity."
        )
    # Normalize energy by the finest trajectory's greatest absolute energy change,
    # including intermediate times; an explicit floor handles a zero-heat study.
    energy_scale = max(1e-9, max(abs(s["stored_energy_change_j"]) for s in states[-1]))
    changes = []
    for a, b in zip(states, states[1:]):
        changes.append(
            dict(
                max_nodal_temperature_change_k=max(
                    float(
                        np.max(abs(np.array(x["temperature_k"]) - y["temperature_k"]))
                    )
                    for x, y in zip(a, b)
                ),
                max_energy_change_j=max(
                    abs(x["stored_energy_change_j"] - y["stored_energy_change_j"])
                    for x, y in zip(a, b)
                ),
            )
        )
        changes[-1]["relative_energy_change"] = (
            changes[-1]["max_energy_change_j"] / energy_scale
        )
    met = (
        changes[-1]["max_nodal_temperature_change_k"] <= plan.temperature_limit_k
        and changes[-1]["relative_energy_change"] <= plan.energy_relative_limit
    )
    return dict(
        rows=rows,
        changes=changes,
        energy_scale_j=energy_scale,
        criteria_met=bool(met),
        nodes=len(base.mesh.nodes),
        elements=len(base.mesh.tetrahedra),
        sample_times_s=base.time_points_s[1:],
        scope="Timestep sensitivity at every base time on one identical mesh. No mesh-convergence claim, extrapolation or error bound.",
    )


def run_timestep_study(plan, root="runs", *, executable=None, cancel_event=None):
    plan = TransientThermalStudy.model_validate(
        plan.model_dump() if isinstance(plan, TransientThermalStudy) else plan
    )
    folder = new_run(plan, root, "thermal-timestep-study")
    report = dict(
        schema_version="1.0",
        kind="thermal_timestep_study_run",
        request_sha256=case_digest(plan),
        status="failed",
        passed=False,
        records=[],
    )
    try:
        if cancel_event is not None and cancel_event.is_set():
            raise CaseError("Timestep study cancelled.")
        mesh = mesh_transient_bar(
            plan.recipe, folder / "meshes", cancel_event=cancel_event
        )
        report["mesh_directory"] = mesh.relative_to(folder).as_posix()
        base = TransientThermalCase.model_validate_json(_bytes(mesh / "case.json"))
        for factor in (1, 2, 4):
            if cancel_event is not None and cancel_event.is_set():
                raise CaseError("Timestep study cancelled between solves.")
            path = solve_transient_thermal(
                refined_case(base, factor),
                folder / "solves",
                executable=executable,
                cancel_event=cancel_event,
            )
            report["records"].append(path.relative_to(folder).as_posix())
            check_study_budget(folder)
        report["results"] = derive_timestep_study(folder, plan, report)
        report["passed"] = report["results"]["criteria_met"]
        report["status"] = "criteria_met" if report["passed"] else "criteria_not_met"
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        if cancel_event is not None and cancel_event.is_set():
            report["status"] = "cancelled"
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def read_timestep_study(directory, *, expected_report=None):
    root, report = verified_inventory(directory, maximum=2000)
    if (
        report.get("kind") != "thermal_timestep_study_run"
        or report.get("schema_version") != "1.0"
        or report.get("status") not in ("criteria_met", "criteria_not_met")
        or "error" in report
        or report.get("linked_artifacts") != []
    ):
        raise CaseError("Only complete native timestep studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Timestep study changed since review; reopen it.")
    plan = TransientThermalStudy.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(plan):
        raise CaseError("Timestep study request digest mismatch.")
    result = derive_timestep_study(root, plan, report)
    if (
        not _same(report.get("results"), result, absolute=1e-12)
        or report.get("passed") is not result["criteria_met"]
        or (report["status"] == "criteria_met") != result["criteria_met"]
    ):
        raise CaseError(
            "Timestep comparisons/status do not reproduce from native children."
        )
    # No substituted or ignored additional native solve can hide in the parent.
    children = {
        p.relative_to(root).as_posix()
        for p in (root / "solves").glob("*")
        if p.is_dir()
    }
    if children != set(report["records"]):
        raise CaseError("Unaccounted timestep study child.")
    return dict(directory=root, request=plan, result=result, report=report)


def export_timestep_csv(directory, output, *, expected_report=None):
    loaded = read_timestep_study(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.suffix.lower() != ".csv" or path.exists():
        raise CaseError("Choose a new CSV outside the study archive.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".timestep-" + uuid4().hex + ".csv")
    try:
        with stage.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "factor",
                    "steps",
                    "max_dt_s",
                    "peak_temperature_k",
                    "final_energy_change_j",
                    "max_temperature_change_from_previous_k",
                    "relative_energy_change_from_previous",
                ]
            )
            for i, r in enumerate(loaded["result"]["rows"]):
                change = loaded["result"]["changes"][i - 1] if i else {}
                w.writerow(
                    [
                        r[k]
                        for k in (
                            "factor",
                            "steps",
                            "max_dt_s",
                            "peak_temperature_k",
                            "final_energy_change_j",
                        )
                    ]
                    + [
                        change.get("max_nodal_temperature_change_k", ""),
                        change.get("relative_energy_change", ""),
                    ]
                )
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
