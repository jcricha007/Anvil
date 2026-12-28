"""Headless eigenanalysis commands share the desktop services."""

import json
from pathlib import Path
from .solid_eigen import SolidEigenRequest
from .io import read_utf8_text, write_json_record


def configure(subs):
    p = subs.add_parser(
        "eigen-request", help="Wrap an existing solid case in an eigenanalysis request"
    )
    p.add_argument("case", type=Path)
    p.add_argument("--analysis", choices=["modal", "buckling"], default="modal")
    p.add_argument("--density", type=float)
    p.add_argument("--modes", type=int, default=6)
    p.add_argument("--timeout", type=float, default=300)
    p.add_argument("--output", type=Path, required=True)
    for command in ["solve-eigen", "export-eigen-input"]:
        p = subs.add_parser(command)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if command == "solve-eigen":
            p.add_argument("--executable", type=Path)
    for command in [
        "inspect-eigen-run",
        "copy-eigen-run",
        "export-eigen-csv",
        "export-eigen-vtu",
    ]:
        p = subs.add_parser(command)
        p.add_argument("run", type=Path)
        if command != "inspect-eigen-run":
            p.add_argument("--output", type=Path, required=True)
        if command == "export-eigen-vtu":
            p.add_argument("--mode", type=int, default=1)
    p = subs.add_parser("acceptance-eigen")
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")
    p.add_argument("--output", type=Path, default=Path("runs"))


def dispatch(a):
    cmd = a.command
    if cmd == "eigen-request":
        from .solids import SolidCase

        r = SolidEigenRequest(
            case=SolidCase.model_validate_json(read_utf8_text(a.case)),
            analysis=a.analysis,
            modes=a.modes,
            density_kg_m3=a.density,
            timeout_s=a.timeout,
        )
        write_json_record(r, a.output)
        payload = dict(request=str(a.output))
    elif cmd in ["solve-eigen", "export-eigen-input"]:
        from .solid_eigen import solve_eigen, export_eigen_input

        r = SolidEigenRequest.model_validate_json(read_utf8_text(a.request))
        p = (
            solve_eigen(r, a.output, executable=a.executable)
            if cmd == "solve-eigen"
            else export_eigen_input(r, a.output)
        )
        payload = dict(
            directory=str(p),
            status="eigen_checks_passed" if cmd == "solve-eigen" else "export_only",
        )
    elif cmd in [
        "inspect-eigen-run",
        "copy-eigen-run",
        "export-eigen-csv",
        "export-eigen-vtu",
    ]:
        from .eigen_archives import (
            read_eigen_run,
            copy_eigen_run,
            export_eigen_csv,
            export_eigen_vtu,
        )

        if cmd == "inspect-eigen-run":
            loaded = read_eigen_run(a.run)
            payload = dict(
                report=loaded["report"], warnings=loaded["result"]["warnings"],
                participation=loaded["participation"],
            )
        elif cmd == "export-eigen-vtu":
            payload = dict(file=str(export_eigen_vtu(a.run, a.output, mode=a.mode)))
        else:
            payload = dict(
                directory=str(
                    (copy_eigen_run if cmd == "copy-eigen-run" else export_eigen_csv)(
                        a.run, a.output
                    )
                )
            )
    elif cmd == "acceptance-eigen":
        from .eigen_acceptance import eigen_acceptance

        p, r = eigen_acceptance(
            a.output, executable=a.executable, require_native=a.require_native
        )
        print(
            json.dumps(
                dict(directory=str(p), **{k: v for k, v in r.items() if k != "files"}),
                indent=2,
            )
        )
        return (
            0
            if r.get("passed")
            or (not a.require_native and r.get("status") == "native_unavailable")
            else 1
        )
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
