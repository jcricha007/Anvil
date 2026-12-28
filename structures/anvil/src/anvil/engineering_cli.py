"""Shared engineering commands, kept separate from the membrane CLI."""

import json
from pathlib import Path
from .io import read_utf8_text, write_json_record
from .structural import StructuralCase, render_structural_deck
from .thermal import ThermalCase, write_elmer_input, solve_thermal
from .transfer import PressureSurface, transfer_pressure, transfer_temperature
from .engineering_runs import (
    solve_structural,
    read_engineering_run,
    copy_engineering_run,
    export_engineering_csv,
)


def configure(subs):
    demo = subs.add_parser(
        "engineering-demo",
        help="Write a frame, flat shell, thermal or thermal-expansion example",
    )
    demo.add_argument(
        "kind", choices=["frame", "shell", "thermal", "thermal-expansion"]
    )
    demo.add_argument("path", type=Path)
    demo.add_argument("--overwrite", action="store_true")
    for name in [
        "solve-structure",
        "solve-thermal",
        "export-structure",
        "export-thermal",
    ]:
        p = subs.add_parser(name)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if name.startswith("solve"):
            p.add_argument("--executable", type=Path)
            p.add_argument("--timeout", type=float, default=120)
            if name == "solve-structure":
                p.add_argument("--transfer-audit", type=Path)
    for name in [
        "inspect-engineering-run",
        "copy-engineering-run",
        "export-engineering-csv",
    ]:
        p = subs.add_parser(name)
        p.add_argument("run", type=Path)
        if name != "inspect-engineering-run":
            p.add_argument("--output", type=Path, required=True)
    for name, source in [
        ("transfer-pressure", "surface"),
        ("transfer-temperature", "thermal_run"),
    ]:
        p = subs.add_parser(name)
        p.add_argument(source, type=Path)
        p.add_argument("structure", type=Path)
        p.add_argument("--output", type=Path, required=True)
    p = subs.add_parser(
        "acceptance",
        help="Run the complete preCICE prerequisite native benchmark batch; missing runtimes are reported",
    )
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--mystran", type=Path)
    p.add_argument("--elmer", type=Path)
    p.add_argument("--require-native", action="store_true")


def dispatch(args):
    command = args.command
    if command == "engineering-demo":
        from .engineering_examples import portal_frame, shell_plate, thermal_plate

        request = {
            "frame": portal_frame,
            "shell": shell_plate,
            "thermal": thermal_plate,
            "thermal-expansion": lambda: thermal_plate(mechanical=True),
        }[args.kind]()
        print(write_json_record(request, args.path, overwrite=args.overwrite))
    elif command in [
        "solve-structure",
        "solve-thermal",
        "export-structure",
        "export-thermal",
    ]:
        cls = StructuralCase if command.endswith("structure") else ThermalCase
        c = cls.model_validate_json(read_utf8_text(args.request))
        if command.startswith("solve"):
            folder = (solve_structural if cls == StructuralCase else solve_thermal)(
                c,
                args.output,
                executable=args.executable,
                timeout_s=args.timeout,
                **(
                    {
                        "transfer_audit": (
                            json.loads(read_utf8_text(args.transfer_audit))
                            if args.transfer_audit
                            else None
                        )
                    }
                    if cls == StructuralCase
                    else {}
                )
            )
            print(
                json.dumps(
                    {
                        "run_directory": str(folder),
                        "status": "verified",
                        "checks": read_engineering_run(folder)["report"]["checks"],
                    },
                    indent=2,
                )
            )
        else:
            from .engineering_runs import new_run

            folder = new_run(c, args.output, "engineering-input")
            if cls == StructuralCase:
                (folder / "model.bdf").write_text(
                    render_structural_deck(c), encoding="ascii"
                )
            else:
                write_elmer_input(c, folder)
            print(
                json.dumps(
                    {
                        "export_directory": str(folder),
                        "status": "export_only",
                        "native_solver_executed": False,
                    },
                    indent=2,
                )
            )
    elif command in [
        "inspect-engineering-run",
        "copy-engineering-run",
        "export-engineering-csv",
    ]:
        loaded = read_engineering_run(args.run)
        if command == "inspect-engineering-run":
            print(
                json.dumps(
                    {"name": loaded["request"].name, **loaded["report"]}, indent=2
                )
            )
        else:
            print(
                (
                    copy_engineering_run
                    if command == "copy-engineering-run"
                    else export_engineering_csv
                )(args.run, args.output)
            )
    elif command in ["transfer-pressure", "transfer-temperature"]:
        c = StructuralCase.model_validate_json(read_utf8_text(args.structure))
        request, audit = (
            transfer_pressure(
                PressureSurface.model_validate_json(read_utf8_text(args.surface)), c
            )
            if command == "transfer-pressure"
            else transfer_temperature(args.thermal_run, c)
        )
        # An atomic new folder binds the transferred request and its audit.
        args.output.mkdir(parents=True, exist_ok=False)
        write_json_record(request, args.output / "structure.json")
        (args.output / "transfer-audit.json").write_text(
            json.dumps(audit, indent=2) + "\n", encoding="utf-8"
        )
        print(args.output / "structure.json")
    elif command == "acceptance":
        from .acceptance import run_acceptance

        folder, report = run_acceptance(
            args.output,
            mystran=args.mystran,
            elmer=args.elmer,
            require_native=args.require_native,
        )
        print(
            json.dumps(
                {
                    "acceptance_directory": str(folder),
                    "status": report["status"],
                    "passed": report["passed"],
                    "full_native_acceptance": report["full_native_acceptance"],
                    "checks": [
                        {k: v for k, v in row.items() if k != "detail"}
                        for row in report["checks"]
                    ],
                },
                indent=2,
            )
        )
        return 0 if report["passed"] else 2
    else:
        return None
    return 0
