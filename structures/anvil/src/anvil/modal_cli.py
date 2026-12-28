"""Prepared modal study requests, native execution, replay and CSV export."""

import json
from pathlib import Path
from .modal_studies import ModalStudyRequest, run_modal_study
from .modal_study_archives import read_modal_study, export_modal_study_csv
from .io import read_utf8_text, write_json_record


def configure(subs):
    p = subs.add_parser(
        "modal-study-request", help="Prepare a clamped-box modal refinement request"
    )
    for flag, default in [
        ("length", 0.5),
        ("width", 0.03),
        ("height", 0.02),
        ("mesh-size", 0.05),
        ("ratio", 1.4),
    ]:
        p.add_argument("--" + flag, type=float, default=default)
    p.add_argument("--modes", type=int, default=4)
    p.add_argument("--levels", type=int, default=3)
    p.add_argument("--output", type=Path, required=True)
    for command in ("run-modal-study", "inspect-modal-study", "export-modal-study-csv"):
        p = subs.add_parser(command)
        p.add_argument("request" if command == "run-modal-study" else "run", type=Path)
        if command == "run-modal-study":
            p.add_argument("--executable", type=Path)
            p.add_argument("--output", type=Path, default=Path("runs"))
        elif command == "export-modal-study-csv":
            p.add_argument("--output", type=Path, required=True)
    p = subs.add_parser("acceptance-modal-studies")
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))


def dispatch(args):
    cmd = args.command
    if cmd == "modal-study-request":
        from .solids import SolidGeometry

        r = ModalStudyRequest(
            geometry=SolidGeometry(
                length_m=args.length,
                width_m=args.width,
                height_m=args.height,
                mesh_size_m=args.mesh_size,
            ),
            modes=args.modes,
            mesh_levels=args.levels,
            mesh_ratio=args.ratio,
        )
        write_json_record(r, args.output)
        payload = dict(request=str(args.output))
    elif cmd == "run-modal-study":
        request = ModalStudyRequest.model_validate_json(read_utf8_text(args.request))
        p, report = run_modal_study(request, args.output, executable=args.executable)
        payload = dict(
            directory=str(p), status=report["status"], criteria_met=report["passed"]
        )
    elif cmd == "inspect-modal-study":
        loaded = read_modal_study(args.run)
        payload = dict(
            directory=str(loaded["directory"]),
            status=loaded["report"]["status"],
            results=loaded["results"],
        )
    elif cmd == "export-modal-study-csv":
        payload = dict(directory=str(export_modal_study_csv(args.run, args.output)))
    elif cmd == "acceptance-modal-studies":
        from .modal_acceptance import modal_acceptance

        p, report = modal_acceptance(
            args.output, executable=args.executable, require_native=args.require_native
        )
        print(
            json.dumps(
                dict(
                    directory=str(p),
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
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
