"""Structural project preparation, native execution and checked exports."""

import hashlib
import json
import re
from pathlib import Path
from .io import read_utf8_text, write_json_record
from .models import CaseError
from .structural_projects import StructuralProject, project_from_case
from .structural_project_runs import (
    run_structural_project,
    read_structural_project_run,
    export_structural_project_inputs,
    export_structural_project_csv,
    export_structural_project_vtu,
)


def _read_run_record(path, expected_record_sha256=None):
    from .beam_archives import _bytes
    from .scoped_structural_inspection import structural_run_inventory

    if path.is_symlink() or not path.is_dir():
        raise CaseError("Choose a regular structural project archive.")
    try:
        raw = _bytes(path / "run.json", 512 * 1024)
        record = structural_run_inventory(raw)
    except ValueError as exc:
        raise CaseError(f"Retained run record refused: {exc}") from exc
    record_sha256 = hashlib.sha256(raw).hexdigest()
    if expected_record_sha256 is not None and record_sha256 != expected_record_sha256:
        raise CaseError("Retained run record does not match the expected SHA-256.")
    entries = record.get("records")
    error = record.get("error")
    if type(entries) is not list or (error is not None and type(error) is not str):
        raise CaseError("Invalid retained case list or error record.")
    return record, record_sha256


def configure(subs):
    for command in (
        "structural-project-from-case",
        "run-structural-project",
        "export-structural-inputs",
    ):
        p = subs.add_parser(command)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, required=True)
        if command == "run-structural-project":
            p.add_argument("--executable", type=Path)
    p = subs.add_parser(
        "describe-structural-request",
        help="Summarize a saved project request without executing any solves",
    )
    p.add_argument("request", type=Path)
    p.add_argument("--include-selections", action="store_true",
                   help="Include named selection types, sizes, and referencing cases")
    p = subs.add_parser(
        "compare-structural-requests",
        help="Compare two saved requests without solving or opening result archives",
    )
    p.add_argument("left", type=Path)
    p.add_argument("right", type=Path)
    p = subs.add_parser(
        "inspect-structural-run-record",
        help="Read a retained run manifest without reopening results",
    )
    p.add_argument("run", type=Path)
    p.add_argument("--expected-record-sha256",
                   help="Require the exact SHA-256 of the retained run.json bytes")
    p = subs.add_parser(
        "compare-structural-run-records",
        help="Compare declared run identities and inventories without replay",
    )
    p.add_argument("left", type=Path)
    p.add_argument("right", type=Path)
    p.add_argument("--brief", action="store_true",
                   help="Show declared comparison counts without filenames or digests")
    for command in (
        "inspect-structural-project",
        "export-structural-csv",
        "export-structural-vtu",
    ):
        p = subs.add_parser(command)
        p.add_argument("run", type=Path)
        if command == "inspect-structural-project":
            p.add_argument("--expected-request-sha256")
            p.add_argument("--summary-only", action="store_true",
                           help="Replay completely, then omit detailed rows from JSON output")
            p.add_argument("--case", help="After replay, report only this exact load-case name")
        else:
            p.add_argument("--output", type=Path, required=True)
        if command == "export-structural-vtu":
            p.add_argument("--row", type=int, default=0)
    p = subs.add_parser("acceptance-structural-projects")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(args):
    command = args.command
    if command == "structural-project-from-case":
        from .assemblies import BondedAssemblyCase
        from .solids import SolidCase

        data = json.loads(read_utf8_text(args.request))
        case = (
            BondedAssemblyCase if data.get("kind") == "bonded_assembly" else SolidCase
        ).model_validate(data)
        write_json_record(project_from_case(case), args.output)
        payload = dict(request=str(args.output))
    elif command in {"run-structural-project", "export-structural-inputs"}:
        p = StructuralProject.model_validate_json(read_utf8_text(args.request))
        if command == "run-structural-project":
            path = run_structural_project(p, args.output, executable=args.executable)
            read_structural_project_run(path)
            payload = dict(directory=str(path), status="project_checks_passed")
        else:
            path = export_structural_project_inputs(p, args.output)
            payload = dict(
                directory=str(path), status="export_only", native_solver_executed=False
            )
    elif command == "describe-structural-request":
        from .io import case_digest

        project = StructuralProject.model_validate_json(read_utf8_text(args.request))
        payload = dict(
            format="anvil-structural-request-summary",
            schema_version="1.0",
            status="request_validated",
            project_name=project.name,
            request_sha256=case_digest(project),
            mesh_sha256=project.mesh_sha256,
            units=project.units,
            mesh=dict(nodes=len(project.mesh.nodes), elements=len(project.mesh.tetrahedra)),
            bodies=[body.name for body in project.bodies],
            cases=[dict(name=case.name, factors=case.factors) for case in project.cases],
            planned_solve_count=sum(len(case.factors) for case in project.cases),
            native_solver_executed=False,
            result_checks="not_assessed",
        )
        if args.include_selections:
            payload["selections"] = [
                dict(name=name, kind="nodes" if selected.nodes else "faces",
                     entry_count=len(selected.nodes or selected.faces),
                     boundary_cases=[case.name for case in project.cases
                                     if any(b.selection == name for b in case.boundaries)],
                     load_cases=[case.name for case in project.cases
                                 if any(load.selection == name for load in case.loads)])
                for name, selected in sorted(project.selections.items())
            ]
    elif command == "compare-structural-requests":
        from .io import case_digest

        a = StructuralProject.model_validate_json(read_utf8_text(args.left))
        b = StructuralProject.model_validate_json(read_utf8_text(args.right))
        a_sha, b_sha = case_digest(a), case_digest(b)
        a_cases = {case.name: case.model_dump(mode="json") for case in a.cases}
        b_cases = {case.name: case.model_dump(mode="json") for case in b.cases}
        payload = dict(
            format="anvil-structural-request-comparison",
            schema_version="1.0",
            left_request_sha256=a_sha,
            right_request_sha256=b_sha,
            same_request=a_sha == b_sha,
            same_mesh=a.mesh_sha256 == b.mesh_sha256,
            left_only_cases=sorted(a_cases.keys() - b_cases.keys()),
            right_only_cases=sorted(b_cases.keys() - a_cases.keys()),
            changed_case_definitions=sorted(
                name for name in a_cases.keys() & b_cases.keys()
                if a_cases[name] != b_cases[name]
            ),
            same_case_order=list(a_cases) == list(b_cases),
            native_solver_executed=False,
            result_checks="not_assessed",
        )
    elif command == "inspect-structural-run-record":
        expected = args.expected_record_sha256
        if expected is not None and not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise CaseError("Expected record identity must be 64 lowercase hex characters.")
        record, record_sha256 = _read_run_record(args.run, expected)
        payload = dict(
            format="anvil-structural-run-record-summary",
            schema_version="1.0",
            record_sha256=record_sha256,
            recorded_status=record["status"],
            recorded_passed=record["passed"],
            request_sha256=record["request_sha256"],
            declared_member_count=len(record["files"]),
            declared_case_count=len(record["records"]),
            recorded_error=record.get("error"),
            artifact_checks="not_performed",
            native_replay="not_performed",
        )
    elif command == "compare-structural-run-records":
        left, _ = _read_run_record(args.left)
        right, _ = _read_run_record(args.right)
        lfiles, rfiles = left["files"], right["files"]
        payload = dict(
            format="anvil-structural-run-record-comparison",
            schema_version="1.0",
            declared_same_request=left["request_sha256"] == right["request_sha256"],
            left={k: left[k] for k in ("request_sha256", "status", "passed")},
            right={k: right[k] for k in ("request_sha256", "status", "passed")},
            left_only=sorted(lfiles.keys() - rfiles.keys()),
            right_only=sorted(rfiles.keys() - lfiles.keys()),
            different_declared_digests=sorted(
                name for name in lfiles.keys() & rfiles.keys() if lfiles[name] != rfiles[name]
            ),
            artifact_checks="not_performed",
            native_replay="not_performed",
        )
    elif command == "inspect-structural-project":
        expected = args.expected_request_sha256
        if expected is not None and not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise CaseError("Expected request identity must be 64 lowercase hex characters.")
        loaded = read_structural_project_run(args.run)
        request_sha256 = loaded["report"]["request_sha256"]
        if expected is not None and request_sha256 != expected:
            raise CaseError("Checked archive belongs to a different request.")
        result = dict(loaded["result"])
        if args.case is not None:
            rows = [row for row in result["rows"] if row["case"] == args.case]
            if not rows:
                raise CaseError(f"No case named {args.case!r} in the checked run.")
            result["rows"] = rows
            result["selected_case"] = args.case
        if args.summary_only:
            result["row_count"] = len(result.pop("rows"))
            result["rows_omitted"] = True
        payload = dict(
            directory=str(args.run),
            status=loaded["report"]["status"],
            request_sha256=request_sha256,
            mesh_sha256=loaded["project"].mesh_sha256,
            expected_request_match=True if expected is not None else None,
            **result,
        )
    elif command == "export-structural-csv":
        payload = dict(
            directory=str(export_structural_project_csv(args.run, args.output))
        )
    elif command == "export-structural-vtu":
        payload = dict(
            file=str(export_structural_project_vtu(args.run, args.output, row=args.row))
        )
    elif command == "acceptance-structural-projects":
        from .structural_project_acceptance import structural_project_acceptance

        path, report = structural_project_acceptance(
            args.output, executable=args.executable
        )
        print(
            json.dumps(dict(directory=str(path), **report), indent=2, allow_nan=False)
        )
        return (
            0
            if report["passed"]
            or (not args.require_native and report["status"] == "native_unavailable")
            else 2
        )
    else:
        return None
    if command == "compare-structural-run-records" and args.brief:
        same = "same" if payload["declared_same_request"] else "different"
        print(f"Declared request: {same}")
        print(f"Recorded status: {payload['left']['status']} -> {payload['right']['status']}")
        print(f"Declared members: {len(payload['left_only'])} left-only; "
              f"{len(payload['right_only'])} right-only; "
              f"{len(payload['different_declared_digests'])} with changed digests")
        print("Archive members were not verified; no solver replay was performed.")
    else:
        print(json.dumps(payload, indent=2, allow_nan=False))
    return 0
