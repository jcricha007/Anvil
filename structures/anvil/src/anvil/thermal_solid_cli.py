"""Headless thermal solid preparation, solve, replay and export commands."""

import json
from pathlib import Path
from .io import read_utf8_text
from .thermal_solids import SolidThermalCase
from .thermal_solid_native import solve_thermal_solid, export_thermal_solid_input
from .thermal_solid_meshing import ThermalBarRequest, mesh_thermal_bar, run_thermal_bar
from .thermal_solid_archives import read_thermal_solid_run, export_thermal_solid_csv, export_thermal_solid_vtu


def configure(subs):
    for command in ("mesh-thermal-bar", "run-thermal-bar", "solve-thermal-solid", "export-thermal-solid-input",
                    "inspect-thermal-solid-run", "export-thermal-solid-csv", "export-thermal-solid-vtu"):
        p = subs.add_parser(command)
        p.add_argument("source", type=Path, help="Request JSON, or checked thermal solid archive")
        if command != "inspect-thermal-solid-run":
            p.add_argument("--output", type=Path, required=True)
        if command in {"run-thermal-bar", "solve-thermal-solid"}:
            p.add_argument("--executable", type=Path)
    p = subs.add_parser("acceptance-thermal-solids", help="Fresh native thermal analytical and refinement checks")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(a):
    cmd = a.command
    if cmd == "acceptance-thermal-solids":
        from .thermal_solid_acceptance import thermal_solid_acceptance

        path, report = thermal_solid_acceptance(a.output, executable=a.executable)
        print(json.dumps(dict(directory=str(path), **{k:v for k,v in report.items() if k != "files"}), indent=2))
        return 0 if report["passed"] or (not a.require_native and report["status"] == "native_unavailable") else 1
    if cmd in {"mesh-thermal-bar", "run-thermal-bar"}:
        request = ThermalBarRequest.model_validate_json(read_utf8_text(a.source))
        path = (mesh_thermal_bar(request, a.output) if cmd == "mesh-thermal-bar"
                else run_thermal_bar(request, a.output, executable=a.executable))
        payload = dict(directory=str(path), status="mesh_prepared" if cmd == "mesh-thermal-bar" else "heat_checks_passed")
    elif cmd in {"solve-thermal-solid", "export-thermal-solid-input"}:
        request = SolidThermalCase.model_validate_json(read_utf8_text(a.source))
        path = (solve_thermal_solid(request, a.output, executable=a.executable) if cmd == "solve-thermal-solid"
                else export_thermal_solid_input(request, a.output))
        payload = dict(directory=str(path), status="heat_checks_passed" if cmd == "solve-thermal-solid" else "export_only")
    elif cmd == "inspect-thermal-solid-run":
        loaded = read_thermal_solid_run(a.source)
        payload = dict(report=loaded["report"], bodies=loaded["result"]["bodies"],
                       interfaces=loaded["result"]["interfaces"], warnings=loaded["result"]["warnings"])
    elif cmd in {"export-thermal-solid-csv", "export-thermal-solid-vtu"}:
        path = (export_thermal_solid_csv if cmd == "export-thermal-solid-csv" else export_thermal_solid_vtu)(a.source, a.output)
        payload = dict(output=str(path))
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
