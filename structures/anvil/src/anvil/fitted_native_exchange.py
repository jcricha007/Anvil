"""Owned Windows SU2 participant for a solved installed assembly, followed by offline replay."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

import numpy as np

from . import general_fsi_native as native
from .beam_archives import _bytes, _json
from .fitted_case import digest
from .fitted_exchange import Plan, exchange, position_tolerance
from .fitted_publish import publish_new
from .general_fsi import Budget


def run(plan, base, output, *, su2_def, su2_cfd, recipe=None, cancel_event=None, progress=print):
    from whisper.captured_project_setup import _no_link_path
    from whisper.models import RunManifest
    from whisper.preparation import ExternalFlowRecipe
    from .whisper_guard import export_pressure, inspect_pressure
    from .fsi_native import tetra_mesh, verify_deformation
    if os.name != "nt":
        raise RuntimeError("Use the Windows owned solver runtime for this participant.")
    plan = Plan.model_validate(plan)
    if plan.replies:
        raise ValueError("Start with a new exchange plan without replies.")
    installed = (Path(base)/plan.directory).absolute()
    root = Path(output).absolute()
    _no_link_path(installed)
    _no_link_path(root.parent)
    if root.resolve().is_relative_to(installed.resolve()):
        raise ValueError("Write the native exchange outside the installed assembly.")
    exes = dict(su2_def=Path(su2_def), su2_cfd=Path(su2_cfd))
    for value in exes.values():
        if not value.is_absolute() or value.suffix.lower() != ".exe" or not value.is_file():
            raise ValueError("Select absolute Windows SU2 executable paths.")
        _no_link_path(value)
    pins = {k: sha256(v.read_bytes()).hexdigest() for k, v in exes.items()}
    root.mkdir()
    budget = Budget(plan.settings, root, cancel_event)
    budget.check()
    packet = inspect_pressure(installed/"pressure", checkpoint=budget.check)
    if packet.get("source_kind") == "slipstream":
        raise ValueError("Use the external exchange for an OpenFOAM participant.")
    captured = export_pressure(installed/"pressure/source", root/"cfd", marker=plan.settings.region,
                               reference_pressure_pa=packet["reference_pressure_pa"], checkpoint=budget.check)
    if captured != packet:
        raise ValueError("Reference packet differs from the installed flight.")
    source = root/"cfd/source"
    if packet.get("source_kind") == "windows_capsule":
        flow = None
    else:
        flow = RunManifest.model_validate_json(native._read(source/"manifest.json")).case
        recipe = ExternalFlowRecipe.model_validate(recipe)
    native._configuration(root, flow, recipe)
    reference = native._read(source/"inputs/mesh.su2")
    tetra_mesh(reference)
    config = native._read(source/"inputs/case.cfg").decode()
    replies = []
    native._write(root/"runtime.json", dict(executable_sha256=pins, baseline_packet_sha256=digest(packet),
                  recipe=recipe.model_dump(mode="json") if recipe else None))

    def check_pins():
        budget.check()
        if any(sha256(v.read_bytes()).hexdigest() != pins[k] for k, v in exes.items()):
            raise ValueError("Selected solver binary changed.")
        if native._read(source/"inputs/mesh.su2") != reference or native._read(source/"inputs/case.cfg").decode() != config:
            raise ValueError("Reference CFD checkpoint changed.")

    def participant(request, key):
        check_pins()
        if request["baseline_packet_sha256"] != digest(packet):
            raise ValueError("The installed flight changed before deformation.")
        trial = root/f"trial-{request['iteration']:02d}"
        trial.mkdir()
        native._write(trial/"request.json", dict(request=request, request_sha256=key))
        motion = np.asarray(request["displacement_m"])
        raw = native.deform_reference(reference, config, packet, motion, trial/"motion", exes["su2_def"], budget)
        positions = np.asarray(request["positions_m"])
        quality = verify_deformation(reference, raw, packet["marker"], positions)
        if quality["maximum_wall_position_error_m"] > position_tolerance(packet, positions):
            raise ValueError("SU2_DEF missed the requested wall motion.")
        native._write(trial/"quality.json", quality)
        check_pins()
        native.execute_fluid_trial(root, trial, raw, flow, recipe, exes, budget)
        check_pins()
        bundle = trial/"pressure"
        current = export_pressure(trial/"cfd", bundle, marker=packet["marker"],
                                  reference_pressure_pa=packet["reference_pressure_pa"], checkpoint=budget.check)
        if native._read(bundle/"source/inputs/mesh.su2") != raw:
            raise ValueError("The solver used a different deformed volume mesh.")
        replies.append(dict(directory=bundle.relative_to(root).as_posix(), request_sha256=key,
                            packet_sha256=digest(current)))
        return bundle

    report = exchange(plan, base, participant=participant, progress=progress, checkpoint=budget.check)
    replay = dict(plan.model_dump(mode="json"), directory=str(installed), replies=replies)
    native._write(root/"replay.json", replay)
    verified = exchange(native._json(root/"replay.json"), root, progress=progress, checkpoint=budget.check)
    if verified != report:
        raise ValueError("The archived fluid and structural exchange failed replay.")
    staged = root/"equilibrium.partial"
    target = root/"equilibrium.json"
    with staged.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2, allow_nan=False)
    if native._json(staged) != verified:
        raise ValueError("Saved equilibrium differs from the verified exchange.")
    check_pins()
    budget.check(force_evidence=True)
    publish_new(lambda: staged.rename(target), target, budget.check)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--su2-def", type=Path, required=True)
    parser.add_argument("--su2-cfd", type=Path, required=True)
    parser.add_argument("--recipe", type=Path, help="Original WHISPER external flow recipe for canonical sources")
    args = parser.parse_args()
    plan = _json(_bytes(args.plan, 1024**2), "exchange plan")
    recipe = _json(_bytes(args.recipe, 1024**2), "recipe") if args.recipe else None
    report = run(plan, args.plan.absolute().parent, args.output, su2_def=args.su2_def, su2_cfd=args.su2_cfd,
                 recipe=recipe)
    print(json.dumps(report["data"]["equilibrium"]["history"][-1]["checks"], allow_nan=False))


if __name__ == "__main__":
    main()
