"""Headless transient conduction, timestep sensitivity, checked review/export."""

import json
from pathlib import Path
from .io import read_utf8_text
from .transient_thermal import TransientThermalCase
from .transient_thermal_meshing import (
    TransientBarRequest,
    mesh_transient_bar,
    run_transient_bar,
)
from .transient_thermal_native import solve_transient_thermal, export_transient_input
from .transient_thermal_archives import (
    read_transient_run,
    export_transient_csv,
    export_transient_vtu,
)
from .transient_thermal_studies import (
    TransientThermalStudy,
    run_timestep_study,
    read_timestep_study,
    export_timestep_csv,
)


def configure(subs):
    for command in (
        "mesh-transient-bar",
        "run-transient-bar",
        "solve-transient-thermal",
        "export-transient-input",
        "inspect-transient-run",
        "export-transient-csv",
        "export-transient-vtu",
        "run-thermal-timestep-study",
        "inspect-thermal-timestep-study",
        "export-thermal-timestep-csv",
    ):
        p = subs.add_parser(command)
        p.add_argument("source", type=Path)
        if not command.startswith("inspect-"):
            p.add_argument("--output", type=Path, required=True)
        if command in (
            "run-transient-bar",
            "solve-transient-thermal",
            "run-thermal-timestep-study",
        ):
            p.add_argument("--executable", type=Path)
        if command == "export-transient-vtu":
            p.add_argument("--step", type=int, required=True)
    p = subs.add_parser("acceptance-transient-thermal")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(a):
    cmd = a.command
    if cmd == "acceptance-transient-thermal":
        from .transient_thermal_acceptance import transient_acceptance

        path, r = transient_acceptance(a.output, executable=a.executable)
        print(
            json.dumps(
                dict(
                    directory=str(path), **{k: v for k, v in r.items() if k != "files"}
                ),
                indent=2,
            )
        )
        return (
            0
            if r["passed"]
            or (not a.require_native and r["status"] == "native_unavailable")
            else 1
        )
    if cmd in ("mesh-transient-bar", "run-transient-bar"):
        r = TransientBarRequest.model_validate_json(read_utf8_text(a.source))
        path = (
            mesh_transient_bar(r, a.output)
            if cmd == "mesh-transient-bar"
            else run_transient_bar(r, a.output, executable=a.executable)
        )
    elif cmd in ("solve-transient-thermal", "export-transient-input"):
        r = TransientThermalCase.model_validate_json(read_utf8_text(a.source))
        path = (
            solve_transient_thermal(r, a.output, executable=a.executable)
            if cmd == "solve-transient-thermal"
            else export_transient_input(r, a.output)
        )
    elif cmd == "run-thermal-timestep-study":
        r = TransientThermalStudy.model_validate_json(read_utf8_text(a.source))
        path = run_timestep_study(r, a.output, executable=a.executable)
        loaded = read_timestep_study(path)
        print(
            json.dumps(
                dict(
                    directory=str(path),
                    status=loaded["report"]["status"],
                    results=loaded["result"],
                ),
                indent=2,
            )
        )
        return 0 if loaded["result"]["criteria_met"] else 1
    elif cmd == "inspect-transient-run":
        loaded = read_transient_run(a.source)
        print(
            json.dumps(
                dict(report=loaded["report"], warnings=loaded["result"]["warnings"]),
                indent=2,
            )
        )
        return 0
    elif cmd == "inspect-thermal-timestep-study":
        loaded = read_timestep_study(a.source)
        print(
            json.dumps(
                dict(status=loaded["report"]["status"], results=loaded["result"]),
                indent=2,
            )
        )
        return 0 if loaded["result"]["criteria_met"] else 1
    elif cmd == "export-transient-csv":
        path = export_transient_csv(a.source, a.output)
    elif cmd == "export-transient-vtu":
        path = export_transient_vtu(a.source, a.output, a.step)
    elif cmd == "export-thermal-timestep-csv":
        path = export_timestep_csv(a.source, a.output)
    else:
        return None
    print(json.dumps(dict(directory=str(path)), indent=2))
    return 0
