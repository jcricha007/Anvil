"""Headless nonlinear static workflows."""

import json
from pathlib import Path
from .solid_nonlinear import SolidNonlinearRequest
from .io import read_utf8_text, write_json_record


def configure(subs):
    p = subs.add_parser("acceptance-nonlinear-studies", help="Fresh native mesh/increment study qualification")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    for command in ("run-nonlinear-study", "inspect-nonlinear-study", "export-nonlinear-study-csv"):
        p = subs.add_parser(command)
        p.add_argument("source", type=Path, help="Study request JSON, or completed study archive")
        if command != "inspect-nonlinear-study":
            p.add_argument("--output", type=Path, required=True)
        if command == "run-nonlinear-study":
            p.add_argument("--executable", type=Path)
    p = subs.add_parser(
        "nonlinear-request", help="Wrap a solid case for large-deformation statics"
    )
    p.add_argument("case", type=Path)
    p.add_argument(
        "--plastic-curve",
        type=Path,
        help="JSON array of true yield stress / equivalent plastic strain points",
    )
    p.add_argument("--initial-increment", type=float, default=0.1)
    p.add_argument("--minimum-increment", type=float, default=1e-6)
    p.add_argument("--maximum-increment", type=float, default=0.1)
    p.add_argument("--maximum-increments", type=int, default=100)
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--output", type=Path, required=True)
    for command in ["solve-nonlinear", "export-nonlinear-input"]:
        p = subs.add_parser(command)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if command == "solve-nonlinear":
            p.add_argument("--executable", type=Path)
    for command in [
        "inspect-nonlinear-run",
        "copy-nonlinear-run",
        "export-nonlinear-csv",
        "export-nonlinear-vtu",
    ]:
        p = subs.add_parser(command)
        p.add_argument("run", type=Path)
        if command != "inspect-nonlinear-run":
            p.add_argument("--output", type=Path, required=True)
        if command == "export-nonlinear-vtu":
            p.add_argument("--increment", type=int)
    p = subs.add_parser(
        "acceptance-nonlinear",
        help="Run native large-deformation and plastic benchmarks",
    )
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))


def dispatch(a):
    cmd = a.command
    if cmd == "acceptance-nonlinear-studies":
        from .nonlinear_study_acceptance import nonlinear_study_acceptance

        path, report = nonlinear_study_acceptance(a.output, executable=a.executable)
        print(json.dumps(dict(directory=str(path), **{k: v for k, v in report.items() if k != "files"}), indent=2))
        return 0 if report["passed"] or (not a.require_native and report["status"] == "native_unavailable") else 1
    elif cmd in {"run-nonlinear-study", "inspect-nonlinear-study", "export-nonlinear-study-csv"}:
        from .nonlinear_studies import NonlinearStudyRequest, run_nonlinear_study
        from .nonlinear_study_archives import read_nonlinear_study, export_nonlinear_study_csv

        if cmd == "run-nonlinear-study":
            request = NonlinearStudyRequest.model_validate_json(read_utf8_text(a.source))
            path, report = run_nonlinear_study(request, a.output, executable=a.executable)
            print(json.dumps(dict(directory=str(path), **{k: v for k, v in report.items() if k != "files"}), indent=2))
            return 0 if report["passed"] else 2
        if cmd == "inspect-nonlinear-study":
            loaded = read_nonlinear_study(a.source)
            payload = dict(directory=str(loaded["directory"]), status=loaded["report"]["status"], results=loaded["results"])
        else:
            payload = dict(directory=str(export_nonlinear_study_csv(a.source, a.output)))
    elif cmd == "nonlinear-request":
        from .solids import SolidCase

        r = SolidNonlinearRequest(
            case=SolidCase.model_validate_json(read_utf8_text(a.case)),
            plastic_curve=(
                json.loads(read_utf8_text(a.plastic_curve)) if a.plastic_curve else []
            ),
            initial_increment=a.initial_increment,
            minimum_increment=a.minimum_increment,
            maximum_increment=a.maximum_increment,
            maximum_increments=a.maximum_increments,
            timeout_s=a.timeout,
        )
        write_json_record(r, a.output)
        payload = dict(request=str(a.output))
    elif cmd in ["solve-nonlinear", "export-nonlinear-input"]:
        from .solid_nonlinear import solve_nonlinear, export_nonlinear_input

        r = SolidNonlinearRequest.model_validate_json(read_utf8_text(a.request))
        p = (
            solve_nonlinear(r, a.output, executable=a.executable)
            if cmd == "solve-nonlinear"
            else export_nonlinear_input(r, a.output)
        )
        payload = dict(
            directory=str(p),
            status=(
                "equilibrium_checks_passed"
                if cmd == "solve-nonlinear"
                else "export_only"
            ),
        )
    elif cmd in [
        "inspect-nonlinear-run",
        "copy-nonlinear-run",
        "export-nonlinear-csv",
        "export-nonlinear-vtu",
    ]:
        from .nonlinear_archives import (
            read_nonlinear_run,
            copy_nonlinear_run,
            export_nonlinear_csv,
            export_nonlinear_vtu,
        )

        if cmd == "inspect-nonlinear-run":
            loaded = read_nonlinear_run(a.run)
            payload = dict(
                report=loaded["report"],
                warnings=loaded["result"]["warnings"],
                increments=len(loaded["result"]["frames"]),
            )
        elif cmd == "export-nonlinear-vtu":
            payload = dict(
                file=str(export_nonlinear_vtu(a.run, a.output, increment=a.increment))
            )
        else:
            payload = dict(
                directory=str(
                    (
                        copy_nonlinear_run
                        if cmd == "copy-nonlinear-run"
                        else export_nonlinear_csv
                    )(a.run, a.output)
                )
            )
    elif cmd == "acceptance-nonlinear":
        from .nonlinear_acceptance import nonlinear_acceptance

        p, report = nonlinear_acceptance(
            a.output, executable=a.executable, require_native=a.require_native
        )
        print(
            json.dumps(
                dict(
                    directory=str(p),
                    **{k: v for k, v in report.items() if k != "files"}
                ),
                indent=2,
            )
        )
        return (
            0
            if report.get("passed")
            or (not a.require_native and report.get("status") == "native_unavailable")
            else 1
        )
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
