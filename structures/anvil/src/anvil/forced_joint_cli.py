"""Independent joint-study CLI registration and dispatch."""
import json
from pathlib import Path
from .beam_archives import _bytes
from .forced_joint_studies import ForcedJointStudy, run_forced_joint_study, read_forced_joint_study, export_forced_joint_csv


def configure(subs):
    p = subs.add_parser("run-forced-joint-study")
    p.add_argument("request", type=Path)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable")
    for command in ("inspect-forced-joint-study", "export-forced-joint-csv", "export-forced-joint-report"):
        p = subs.add_parser(command)
        p.add_argument("directory", type=Path)
        if command.startswith("export"):
            p.add_argument("--output", type=Path, required=True)
    p = subs.add_parser("acceptance-forced-joint")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable")
    p.add_argument("--require-native", action="store_true")


def dispatch(args):
    if args.command == "run-forced-joint-study":
        plan = ForcedJointStudy.model_validate_json(_bytes(args.request))
        path = run_forced_joint_study(plan, args.output, executable=args.executable)
        print(path)
        return 0 if read_forced_joint_study(path)["result"]["criteria_met"] else 1
    if args.command == "inspect-forced-joint-study":
        loaded = read_forced_joint_study(args.directory)
        print(json.dumps(dict(directory=str(loaded["directory"]), status=loaded["report"]["status"],
            request_sha256=loaded["report"]["request_sha256"], **loaded["result"]), indent=2))
        return 0
    if args.command == "export-forced-joint-csv":
        print(export_forced_joint_csv(args.directory, args.output))
        return 0
    if args.command == "export-forced-joint-report":
        from .forced_joint_reports import export_forced_joint_report
        print(export_forced_joint_report(args.directory, args.output))
        return 0
    if args.command == "acceptance-forced-joint":
        from .forced_joint_acceptance import forced_joint_acceptance
        path, report = forced_joint_acceptance(args.output, executable=args.executable, require_native=args.require_native)
        print(json.dumps(dict(directory=str(path), **{k:v for k,v in report.items() if k != "files"}), indent=2))
        return 0 if report["passed"] or (not args.require_native and report["status"] == "native_unavailable") else 1
    return None
