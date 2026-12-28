"""Normal ANVIL CLI commands for the optional FEniCSx backend."""
import json
from pathlib import Path
from .fenics_thermal import solve_fenics_thermal, inspect_fenics_thermal
from .io import read_utf8_text


def configure(subs):
    p = subs.add_parser("solve-fenics-thermal")
    p.add_argument("request", type=Path)
    p.add_argument("--python", type=Path)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--timeout", type=float, default=120)
    p = subs.add_parser("acceptance-fenics-coupling")
    p.add_argument("--request", type=Path)
    p.add_argument("--python", type=Path)
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--timeout", type=float, default=180)
    p = subs.add_parser("inspect-fenics-coupling")
    p.add_argument("directory", type=Path)
    p = subs.add_parser("inspect-fenics-thermal")
    p.add_argument("directory", type=Path)


def dispatch(args):
    if args.command == "acceptance-fenics-coupling":
        from .fenics_coupling import ThermalPairReference, run_thermal_pair
        request = ThermalPairReference.model_validate_json(read_utf8_text(args.request)) if args.request else ThermalPairReference()
        folder, report = run_thermal_pair(request, args.output, python=args.python, timeout_s=args.timeout)
        print(json.dumps({"directory": str(folder), "report": report}, indent=2))
        return 0
    if args.command == "inspect-fenics-coupling":
        from .fenics_coupling import inspect_thermal_pair
        print(json.dumps(inspect_thermal_pair(args.directory), indent=2))
        return 0
    if args.command == "solve-fenics-thermal":
        folder, report = solve_fenics_thermal(json.loads(read_utf8_text(args.request)),
            args.output, python=args.python, timeout_s=args.timeout)
        print(json.dumps({"directory": str(folder), "report": report}, indent=2))
        return 0
    if args.command == "inspect-fenics-thermal":
        print(json.dumps(inspect_fenics_thermal(args.directory), indent=2))
        return 0
    return None
