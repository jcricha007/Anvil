"""Headless bonded assembly preparation, solve, replay and export commands."""

import json
from pathlib import Path
from .io import read_utf8_text
from .assemblies import BondedAssemblyCase, solve_assembly, export_assembly_input
from .assembly_meshing import BondedBarRequest, mesh_bonded_bar, run_bonded_bar
from .assembly_archives import read_assembly_run, export_assembly_csv, export_assembly_vtu


def configure(subs):
    for command in ("mesh-bonded-bar", "run-bonded-bar", "solve-assembly", "export-assembly-input",
                    "inspect-assembly-run", "export-assembly-csv", "export-assembly-vtu"):
        p = subs.add_parser(command)
        p.add_argument("source", type=Path, help="Request JSON, or checked assembly archive")
        if command != "inspect-assembly-run":
            p.add_argument("--output", type=Path, required=True)
        if command in {"run-bonded-bar", "solve-assembly"}:
            p.add_argument("--executable", type=Path)
    p = subs.add_parser("acceptance-assemblies", help="Fresh native bonded-body analytical and refinement checks")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(a):
    cmd = a.command
    if cmd == "acceptance-assemblies":
        from .assembly_acceptance import assembly_acceptance

        path, report = assembly_acceptance(a.output, executable=a.executable)
        print(json.dumps(dict(directory=str(path), **{k:v for k,v in report.items() if k != "files"}), indent=2))
        return 0 if report["passed"] or (not a.require_native and report["status"] == "native_unavailable") else 1
    if cmd in {"mesh-bonded-bar", "run-bonded-bar"}:
        request = BondedBarRequest.model_validate_json(read_utf8_text(a.source))
        path = (mesh_bonded_bar(request, a.output) if cmd == "mesh-bonded-bar"
                else run_bonded_bar(request, a.output, executable=a.executable))
        payload = dict(directory=str(path), status="mesh_prepared" if cmd == "mesh-bonded-bar" else "physical_checks_passed")
    elif cmd in {"solve-assembly", "export-assembly-input"}:
        request = BondedAssemblyCase.model_validate_json(read_utf8_text(a.source))
        path = (solve_assembly(request, a.output, executable=a.executable) if cmd == "solve-assembly"
                else export_assembly_input(request, a.output))
        payload = dict(directory=str(path), status="physical_checks_passed" if cmd == "solve-assembly" else "export_only")
    elif cmd == "inspect-assembly-run":
        loaded = read_assembly_run(a.source)
        payload = dict(report=loaded["report"], bodies=loaded["result"]["bodies"],
                       bonds=loaded["result"]["bonds"], warnings=loaded["result"]["warnings"])
    elif cmd in {"export-assembly-csv", "export-assembly-vtu"}:
        path = (export_assembly_csv if cmd == "export-assembly-csv" else export_assembly_vtu)(a.source, a.output)
        payload = dict(output=str(path))
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
