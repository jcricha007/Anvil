"""Bounded project runs: replay every case before comparison and export."""

import csv
import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4
import shutil
from .models import CaseError
from .io import case_digest
from .engineering_runs import new_run
from .mystran_native import NativeCheckError, MAX_WORK_BYTES
from .beam_archives import _bytes, _json, _same
from .nonlinear_archives import _outside
from .nonlinear_study_archives import seal_study, check_study_budget, _path
from .displacement import (
    solve_displacement,
    read_displacement_run,
    render_displacement_deck,
)
from .structural_projects import StructuralProject, compile_case, summarize_case


def _cancel(event):
    if event is not None and event.is_set():
        raise CaseError(
            "Structural project cancelled; completed native evidence is retained."
        )


def run_structural_project(project, root="runs", *, executable=None, cancel_event=None):
    p = StructuralProject.validated(project)
    _cancel(cancel_event)
    for case in p.cases:
        compile_case(p, case, case.factors[0]).require_excitation()
    folder = new_run(p, root, "structural-project")
    report = dict(
        schema_version="1.0",
        kind="structural_project_run",
        request_sha256=case_digest(p),
        status="failed",
        passed=False,
        records=[],
    )
    try:
        rows = []
        executables = set()
        for case in p.cases:
            for factor in case.factors:
                _cancel(cancel_event)
                request = compile_case(p, case, factor)
                child = solve_displacement(
                    request,
                    folder / "solves",
                    executable=executable,
                    cancel_event=cancel_event,
                )
                loaded = read_displacement_run(child)
                if case_digest(loaded["request"]) != case_digest(request):
                    raise CaseError(
                        "Completed project case differs from submitted request."
                    )
                executables.add(loaded["report"]["executable_sha256"])
                if len(executables) != 1:
                    raise CaseError(
                        "A project comparison must use one native executable identity."
                    )
                report["records"].append(
                    dict(
                        case=case.name,
                        factor=factor,
                        directory=child.relative_to(folder).as_posix(),
                    )
                )
                rows.append(summarize_case(p, case, factor, loaded))
                check_study_budget(folder)
        _cancel(cancel_event)
        result = dict(
            kind="structural_project_result",
            passed=all(r["passed"] for r in rows),
            rows=rows,
            convention="Independent linear elastic solves; factors scale all forces and prescribed translations from zero, not time/history.",
        )
        (folder / "result.json").write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        check_study_budget(folder)
        report.update(status="project_checks_passed", passed=result["passed"])
        return folder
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


def read_structural_project_run(directory, *, expected_report=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular structural project archive.")
    report = _json(_bytes(root / "run.json", 512 * 1024), "project run.json")
    required = dict(
        schema_version="1.0",
        kind="structural_project_run",
        status="project_checks_passed",
        passed=True,
        linked_artifacts=[],
        oversize_artifacts=[],
    )
    if (
        any(report.get(k) != v for k, v in required.items())
        or "error" in report
        or report.get("passed") is not True
    ):
        raise CaseError("Only complete checked structural projects can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Project archive changed since review; reopen it.")
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or len(files) > 2000
        or not {"request.json", "result.json"} <= files.keys()
        or "run.json" in files
    ):
        raise CaseError("Invalid project archive inventory.")
    total = 0
    for name, digest in files.items():
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Project archive checksum/size mismatch.")
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked project artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Missing or unlisted project artifact.")
    p = StructuralProject.model_validate_json(_bytes(root / "request.json"))
    if case_digest(p) != report.get("request_sha256"):
        raise CaseError("Project request identity mismatch.")
    expected = [(c, f) for c in p.cases for f in c.factors]
    records = report.get("records")
    if not isinstance(records, list) or len(records) != len(expected):
        raise CaseError("Incomplete project case series.")
    owned = {"request.json", "result.json"}
    seen = set()
    rows = []
    children = []
    executables = set()
    for record, (case, factor) in zip(records, expected):
        if not isinstance(record, dict) or record.keys() != {
            "case",
            "factor",
            "directory",
        }:
            raise CaseError("Invalid project case record.")
        name = record["directory"]
        if (
            record["case"] != case.name
            or isinstance(record["factor"], bool)
            or record["factor"] != factor
            or not isinstance(name, str)
            or not re.fullmatch(r"solves/displacement-[A-Za-z0-9_.-]+", name)
            or name in seen
        ):
            raise CaseError("Project child identity/order mismatch.")
        seen.add(name)
        loaded = read_displacement_run(_path(root, name))
        if case_digest(loaded["request"]) != case_digest(compile_case(p, case, factor)):
            raise CaseError("Project child does not reproduce its selected load case.")
        owned.update(name + "/" + f for f in ["run.json", *loaded["report"]["files"]])
        executables.add(loaded["report"]["executable_sha256"])
        rows.append(summarize_case(p, case, factor, loaded))
        children.append(loaded)
    if files.keys() != owned:
        raise CaseError("Project contains artifacts outside its recorded cases.")
    if len(executables) != 1:
        raise CaseError("A project comparison must use one native executable identity.")
    result = dict(
        kind="structural_project_result",
        passed=all(r["passed"] for r in rows),
        rows=rows,
        convention="Independent linear elastic solves; factors scale all forces and prescribed translations from zero, not time/history.",
    )
    if not _same(
        _json(_bytes(root / "result.json"), "project results"), result, absolute=1e-10
    ):
        raise CaseError("Project comparisons do not reproduce from native children.")
    return dict(
        directory=root, project=p, report=report, result=result, children=children
    )


def export_structural_project_inputs(project, root="runs"):
    p = StructuralProject.validated(project)
    folder = new_run(p, root, "structural-inputs")
    for i, case in enumerate(p.cases, 1):
        for j, factor in enumerate(case.factors, 1):
            (folder / f"case-{i}-factor-{j}.inp").write_bytes(
                render_displacement_deck(compile_case(p, case, factor)).encode("ascii")
            )
    seal_study(
        folder,
        dict(
            kind="structural_project_inputs",
            status="export_only",
            passed=False,
            native_solver_executed=False,
        ),
    )
    return folder


def export_structural_project_csv(directory, output, *, expected_report=None):
    loaded = read_structural_project_run(directory, expected_report=expected_report)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".structural-csv-" + uuid4().hex)
    stage.mkdir()
    try:
        with (stage / "cases.csv").open("w", newline="", encoding="utf-8") as stream:
            keys = [
                "case",
                "factor",
                "max_displacement_m",
                "max_ip_von_mises_pa",
                "strain_energy_j",
                "applied_force_work_j",
                "prescribed_reaction_work_j",
                "maximum_principal_strain",
                "passed",
            ]
            w = csv.DictWriter(stream, fieldnames=keys)
            w.writeheader()
            for row in loaded["result"]["rows"]:
                w.writerow({k: row[k] for k in keys})
        with (stage / "boundary-response.csv").open(
            "w", newline="", encoding="utf-8"
        ) as stream:
            w = csv.writer(stream)
            w.writerow(
                [
                    "case",
                    "factor",
                    "boundary",
                    "selection",
                    "nodes",
                    "prescribed_ux_m",
                    "prescribed_uy_m",
                    "prescribed_uz_m",
                    "reaction_x_n",
                    "reaction_y_n",
                    "reaction_z_n",
                ]
            )
            for row in loaded["result"]["rows"]:
                for bc in row["boundaries"]:
                    w.writerow(
                        [
                            row["case"],
                            row["factor"],
                            bc["name"],
                            bc["selection"],
                            bc["nodes"],
                            *bc["displacement_m"],
                            *bc["reaction_n"],
                        ]
                    )
        (stage / "checked-results.json").write_text(
            json.dumps(loaded["result"], indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        (stage / "manifest.json").write_text(
            json.dumps(
                dict(
                    request_sha256=case_digest(loaded["project"]),
                    source_manifest_sha256=hashlib.sha256(
                        _bytes(Path(directory) / "run.json")
                    ).hexdigest(),
                    files={
                        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in stage.iterdir()
                    },
                ),
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        target = parent / ("structural-csv-" + uuid4().hex[:12])
        stage.rename(target)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def displacement_grid(loaded):
    import numpy as np
    from .solid_viewer import solid_grid

    c, r = loaded["case"], loaded["result"]
    grid = solid_grid(c)
    grid.point_data["displacement_m"] = np.asarray(r["displacement_m"])
    grid.point_data["reaction_n"] = np.asarray(r["reaction_n"])
    grid.point_data["prescribed_displacement_m"] = np.asarray(
        r["prescribed_displacement_m"]
    )
    grid.cell_data["ip_von_mises_pa"] = np.asarray(r["ip_von_mises_pa"])
    grid.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"] = np.asarray(
        r["ip_stress_pa"]
    ).reshape(-1, 24)
    if "element_body_index" in r:
        grid.cell_data["body_index_zero_based"] = r["element_body_index"]
    grid.field_data["request_sha256"] = [r["request_sha256"]]
    grid.field_data["geometry_reference"] = [
        "reference coordinates; displacement is physical; display scale excluded"
    ]
    return grid


def export_structural_project_vtu(directory, output, *, row=0, expected_report=None):
    loaded = read_structural_project_run(directory, expected_report=expected_report)
    if (
        isinstance(row, bool)
        or not isinstance(row, int)
        or not 0 <= row < len(loaded["children"])
    ):
        raise CaseError("Choose an existing project result row.")
    path = _outside(directory, output)
    if path.suffix.lower() != ".vtu" or path.exists():
        raise CaseError("Choose a new .vtu path outside the project archive.")
    grid = displacement_grid(loaded["children"][row])
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".structural-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
