"""Headless checked harmonic recipe workflows."""
import json
from pathlib import Path
from .beam_archives import _bytes
from .harmonic import HarmonicRequest
from .harmonic_archives import create_harmonic_run, read_harmonic_run, export_harmonic_csv


def configure(subs):
    parser = subs.add_parser("reconstruct-harmonic", help="Reconstruct from a checked eigenbasis; no native harmonic solve")
    parser.add_argument("request", type=Path)
    parser.add_argument("--eigen", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    for command in ("inspect-harmonic", "export-harmonic-csv", "export-harmonic-vtu", "export-harmonic-envelope-vtu", "export-harmonic-cycle"):
        parser = subs.add_parser(command)
        parser.add_argument("directory", type=Path)
        if command.startswith("export"):
            parser.add_argument("--output", type=Path, required=True)
        if command in ('export-harmonic-vtu', 'export-harmonic-envelope-vtu', 'export-harmonic-cycle'):
            parser.add_argument('--frequency-index', type=int, default=0)
        if command == 'export-harmonic-cycle':
            parser.add_argument('--intervals', type=int, default=32)
        if command == 'export-harmonic-vtu':
            parser.add_argument('--phase-rad', type=float, default=0.0)


def dispatch(args):
    from .models import CaseError
    try:
        return _dispatch(args)
    except ValueError as exc:
        raise CaseError(str(exc)) from exc


def _dispatch(args):
    if args.command == "reconstruct-harmonic":
        request = HarmonicRequest.model_validate_json(_bytes(args.request))
        print(create_harmonic_run(request, args.eigen, args.output))
        return 0
    if args.command == "inspect-harmonic":
        print(json.dumps(read_harmonic_run(args.directory)["report"], indent=2))
        return 0
    if args.command == "export-harmonic-csv":
        print(export_harmonic_csv(args.directory, args.output))
        return 0
    if args.command == 'export-harmonic-vtu':
        from .harmonic_fields import export_harmonic_vtu
        print(export_harmonic_vtu(args.directory, args.output, frequency_index=args.frequency_index, phase_rad=args.phase_rad))
        return 0
    if args.command == 'export-harmonic-envelope-vtu':
        from .harmonic_envelopes import export_harmonic_envelope_vtu
        print(export_harmonic_envelope_vtu(args.directory, args.output, frequency_index=args.frequency_index))
        return 0
    if args.command == 'export-harmonic-cycle':
        from .harmonic_animation import export_harmonic_cycle
        print(export_harmonic_cycle(args.directory, args.output, frequency_index=args.frequency_index, intervals=args.intervals))
        return 0
    return None
