"""Prepared elastic prestress requests, native execution and checked replay."""

import json
from pathlib import Path
from .io import read_utf8_text, write_json_record
from .prestressed_modal import (
    PrestressedModalRequest,
    request_from_preload,
    solve_prestressed_modal,
    export_prestressed_input,
)
from .prestressed_archives import read_prestressed_run


def configure(subs):
    p = subs.add_parser(
        "prestressed-modal-request",
        help="Bind modal settings to a checked nonlinear preload",
    )
    p.add_argument("preload", type=Path)
    p.add_argument("--density", type=float, required=True)
    p.add_argument("--modes", type=int, default=6)
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--output", type=Path, required=True)
    for name in ("run-prestressed-modal", "export-prestressed-input"):
        p = subs.add_parser(name)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if name == "run-prestressed-modal":
            p.add_argument("--preload", type=Path)
            p.add_argument("--executable", type=Path)
    p = subs.add_parser("inspect-prestressed-run")
    p.add_argument("run", type=Path)
    p = subs.add_parser("acceptance-prestressed-modal")
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))


def dispatch(args):
    command = args.command
    if command == "prestressed-modal-request":
        r = request_from_preload(
            args.preload,
            density_kg_m3=args.density,
            modes=args.modes,
            timeout_s=args.timeout,
        )
        write_json_record(r, args.output)
        payload = dict(
            request=str(args.output), source_manifest_sha256=r.source_manifest_sha256
        )
    elif command in ("run-prestressed-modal", "export-prestressed-input"):
        r = PrestressedModalRequest.model_validate_json(read_utf8_text(args.request))
        if command == "run-prestressed-modal":
            path = solve_prestressed_modal(
                r,
                args.output,
                executable=args.executable,
                preload_directory=args.preload,
            )
            payload = dict(directory=str(path), status="prestressed_checks_passed")
        else:
            path = export_prestressed_input(r, args.output)
            payload = dict(
                directory=str(path), status="export_only", native_solver_executed=False
            )
    elif command == "inspect-prestressed-run":
        loaded = read_prestressed_run(args.run)
        payload = dict(
            directory=str(loaded["directory"]),
            status=loaded["report"]["status"],
            frequencies_hz=[m["frequency_hz"] for m in loaded["result"]["modes"]],
            preload_checks=loaded["result"]["preload_checks"],
            state_matches=loaded["result"]["state_matches"],
            tangent_checks=loaded["result"]["tangent_checks"],
            eigen_checks=loaded["result"]["checks"],
            participation=loaded["participation"],
        )
    elif command == "acceptance-prestressed-modal":
        from .prestressed_acceptance import prestressed_acceptance

        path, report = prestressed_acceptance(args.output, executable=args.executable)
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
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0
