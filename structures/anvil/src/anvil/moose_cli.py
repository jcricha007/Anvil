"""ANVIL commands for bounded MOOSE conduction and solver-free inspection."""
import json
from pathlib import Path
from .io import read_utf8_text
from .moose_conduction import solve_moose_conduction, inspect_moose_conduction


def configure(subs):
    p = subs.add_parser('solve-moose-mesh-study')
    p.add_argument('request', type=Path)
    p.add_argument('--executable', type=Path)
    p.add_argument('--output', type=Path, default=Path('runs'))
    p.add_argument('--timeout', type=float, default=120)
    p = subs.add_parser('inspect-moose-mesh-study')
    p.add_argument('directory', type=Path)
    p = subs.add_parser('solve-moose-conduction')
    p.add_argument('request', type=Path)
    p.add_argument('--executable', type=Path)
    p.add_argument('--output', type=Path, default=Path('runs'))
    p.add_argument('--timeout', type=float, default=120)
    p = subs.add_parser('inspect-moose-conduction')
    p.add_argument('directory', type=Path)


def dispatch(args):
    if args.command == 'solve-moose-mesh-study':
        from .moose_study import solve_moose_mesh_study
        folder, report = solve_moose_mesh_study(json.loads(read_utf8_text(args.request)), args.output, executable=args.executable, timeout_s=args.timeout)
        print(json.dumps({'directory': str(folder), 'report': report}, indent=2))
        return 0
    if args.command == 'inspect-moose-mesh-study':
        from .moose_study import inspect_moose_mesh_study
        print(json.dumps(inspect_moose_mesh_study(args.directory), indent=2))
        return 0
    if args.command == 'solve-moose-conduction':
        folder, report = solve_moose_conduction(json.loads(read_utf8_text(args.request)), args.output,
                                               executable=args.executable, timeout_s=args.timeout)
        print(json.dumps({'directory':str(folder), 'report':report}, indent=2))
        return 0
    if args.command == 'inspect-moose-conduction':
        print(json.dumps(inspect_moose_conduction(args.directory), indent=2))
        return 0
    return None
