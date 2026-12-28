"""Prepare checked temperature transfer, solve, replay and export thermoelastic solids."""

import json
from pathlib import Path
from .io import read_utf8_text, write_json_record
from .thermoelastic_solids import ThermoelasticSetup, ThermoelasticCase, prepare_thermoelastic_case, solve_thermoelastic, export_thermoelastic_input
from .thermoelastic_archives import read_thermoelastic_run, export_thermoelastic_csv, export_thermoelastic_vtu


def configure(subs):
    p = subs.add_parser("prepare-thermoelastic-solid")
    p.add_argument("source", type=Path, help="Checked steady thermal solid archive")
    p.add_argument("--settings", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True, help="New prepared request JSON")
    for command in ("solve-thermoelastic-solid", "export-thermoelastic-input", "inspect-thermoelastic-run",
                    "export-thermoelastic-csv", "export-thermoelastic-vtu"):
        p = subs.add_parser(command)
        p.add_argument("source", type=Path)
        if command != "inspect-thermoelastic-run":
            p.add_argument("--output", type=Path, required=True)
        if command in {"solve-thermoelastic-solid", "export-thermoelastic-input"}:
            p.add_argument("--thermal-source", type=Path, required=True)
        if command == "solve-thermoelastic-solid":
            p.add_argument("--executable", type=Path)
    p = subs.add_parser("acceptance-thermoelastic-solids")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    p.add_argument("--elmer", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(a):
    cmd = a.command
    if cmd == "acceptance-thermoelastic-solids":
        from .thermoelastic_acceptance import thermoelastic_acceptance

        path, report = thermoelastic_acceptance(a.output, executable=a.executable, elmer=a.elmer)
        print(json.dumps(dict(directory=str(path), **{k: v for k, v in report.items() if k != "files"}), indent=2))
        return 0 if report["passed"] or (not a.require_native and report["status"] == "native_unavailable") else 1
    if cmd == "prepare-thermoelastic-solid":
        from .nonlinear_archives import _outside

        _outside(a.source, a.output)
        setup = ThermoelasticSetup.model_validate_json(read_utf8_text(a.settings))
        case = prepare_thermoelastic_case(a.source, setup)
        write_json_record(case, a.output)
        payload = dict(request=str(a.output), status="prepared", thermal_request_sha256=case.thermal_request_sha256)
    elif cmd in {"solve-thermoelastic-solid", "export-thermoelastic-input"}:
        case = ThermoelasticCase.model_validate_json(read_utf8_text(a.source))
        path = (solve_thermoelastic(case, a.thermal_source, a.output, executable=a.executable)
                if cmd == "solve-thermoelastic-solid" else export_thermoelastic_input(case, a.thermal_source, a.output))
        payload = dict(directory=str(path), status="physical_checks_passed" if cmd == "solve-thermoelastic-solid" else "export_only")
    elif cmd == "inspect-thermoelastic-run":
        loaded = read_thermoelastic_run(a.source)
        payload = dict(report=loaded["report"], bodies=loaded["result"]["bodies"], bonds=loaded["result"]["bonds"],
                       warnings=loaded["result"]["warnings"])
    elif cmd in {"export-thermoelastic-csv", "export-thermoelastic-vtu"}:
        path = (export_thermoelastic_csv if cmd.endswith("csv") else export_thermoelastic_vtu)(a.source, a.output)
        payload = dict(output=str(path))
    else:
        return None
    print(json.dumps(payload, indent=2))
    return 0
