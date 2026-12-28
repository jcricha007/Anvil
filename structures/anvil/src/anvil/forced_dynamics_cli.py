"""CLI routes for fresh forced response, immutable replay and mode sensitivity."""

import json
from pathlib import Path
from .forced_dynamics import ForcedDynamicsRequest
from .forced_dynamics_studies import (
    ForcedModeStudy,
    run_forced_mode_study,
    read_forced_mode_study,
    export_forced_mode_csv,
)
from .forced_dynamics_native import solve_forced_dynamics, export_forced_input
from .forced_dynamics_archives import (
    read_forced_run,
    export_forced_csv,
    export_forced_vtu,
)
from .forced_time_studies import (ForcedTimeStudy, run_forced_time_study, read_forced_time_study, export_forced_time_csv)
from .forced_time_reports import export_forced_time_report
from .beam_archives import _bytes


def configure(subs):
    for name in [
        "solve-forced-response",
        "export-forced-input",
        "run-forced-mode-study",
        "run-forced-time-study",
    ]:
        p = subs.add_parser(name)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if name != "export-forced-input":
            p.add_argument("--executable")
    for name in [
        "inspect-forced-response",
        "inspect-forced-mode-study",
        "inspect-forced-time-study",
        "export-forced-csv",
        "export-forced-vtu",
        "export-forced-mode-csv",
        "export-forced-time-csv",
        "export-forced-time-report",
    ]:
        p = subs.add_parser(name)
        p.add_argument("directory", type=Path)
        if name.startswith("export"):
            p.add_argument("--output", type=Path, required=True)
        if name == "export-forced-vtu":
            p.add_argument("--step", type=int, required=True)
    p = subs.add_parser("acceptance-forced-time")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable")
    p.add_argument("--require-native", action="store_true")
    p = subs.add_parser("acceptance-forced-dynamics")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable")
    p.add_argument("--require-native", action="store_true")


def dispatch(args):
    command = args.command
    if command in (
        "solve-forced-response",
        "export-forced-input",
        "run-forced-mode-study",
        "run-forced-time-study",
    ):
        cls = {"run-forced-mode-study": ForcedModeStudy, "run-forced-time-study": ForcedTimeStudy}.get(command, ForcedDynamicsRequest)
        request = cls.model_validate_json(_bytes(args.request))
        fn = {
            "solve-forced-response": solve_forced_dynamics,
            "export-forced-input": export_forced_input,
            "run-forced-mode-study": run_forced_mode_study,
            "run-forced-time-study": run_forced_time_study,
        }[command]
        kwargs = (
            {} if command == "export-forced-input" else dict(executable=args.executable)
        )
        path = fn(request, args.output, **kwargs)
        print(path)
        return (
            1
            if command in ("run-forced-mode-study", "run-forced-time-study")
            and not (read_forced_time_study if command == "run-forced-time-study" else read_forced_mode_study)(path)["result"]["criteria_met"]
            else 0
        )
    if command in ("inspect-forced-response", "inspect-forced-mode-study", "inspect-forced-time-study"):
        loaded = (
            read_forced_run
            if command == "inspect-forced-response"
            else read_forced_time_study if command == "inspect-forced-time-study" else read_forced_mode_study
        )(args.directory)
        print(
            json.dumps(
                dict(
                    directory=str(loaded["directory"]),
                    status=loaded["report"]["status"],
                    passed=loaded["report"]["passed"],
                    request_sha256=loaded["report"]["request_sha256"],
                ),
                indent=2,
            )
        )
        return 0
    if command in ("export-forced-csv", "export-forced-vtu", "export-forced-mode-csv", "export-forced-time-csv", "export-forced-time-report"):
        fn = {
            "export-forced-csv": export_forced_csv,
            "export-forced-vtu": export_forced_vtu,
            "export-forced-mode-csv": export_forced_mode_csv,
            "export-forced-time-csv": export_forced_time_csv,
            "export-forced-time-report": export_forced_time_report,
        }[command]
        kw = dict(step=args.step) if command == "export-forced-vtu" else {}
        print(fn(args.directory, args.output, **kw))
        return 0
    if command in ("acceptance-forced-dynamics", "acceptance-forced-time"):
        from .forced_dynamics_acceptance import forced_dynamics_acceptance
        from .forced_time_acceptance import forced_time_acceptance
        acceptance = forced_time_acceptance if command == "acceptance-forced-time" else forced_dynamics_acceptance

        path, report = acceptance(
            args.output, executable=args.executable, require_native=args.require_native
        )
        print(
            json.dumps(
                dict(
                    directory=str(path),
                    **{k: v for k, v in report.items() if k != "files"},
                ),
                indent=2,
            )
        )
        return (
            0
            if report["passed"]
            or (not args.require_native and report["status"] == "native_unavailable")
            else 1
        )
    return None
