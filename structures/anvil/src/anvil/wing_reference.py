"""Repeatable mechanical cases on the synthetic installed wing root."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from . import wing_fixture as fixture
from .fitted_case import digest
from .fitted_study import _prepare_case, study


def reference(pin, case, order, level, *, compliant=False):
    if case not in ("shear", "couple") or level not in (1, 2, 3):
        raise ValueError("Unknown reference case or resolution.")
    support = dict(part="Root")
    if compliant:
        # Intersect the back face only, allowing the remaining block to flex.
        support.update(centre_mm=[0., -40., 1.], radius_mm=38.8)
    event = dict(kind="Other", part="Rib", centre_mm=[0., 13., 0.], radius_mm=5.,
                 force_n=[0., 0., float(case == "shear")],
                 moment_nm=[.01 if case == "couple" else 0., 0., 0.])
    return dict(case_name=case, reviewed_step_sha256=pin, element_type=order, size_mm=2/level,
                gravity=[0., 0., 0.], supports=[support], events=[event], resolve_supports=True)


def balance(report, case):
    # 1 N at Y=13 mm or an independent 10 N mm pure couple.
    force, moment = {"shear": (1., .013), "couple": (0., .01)}[case]
    for key, sign in (("applied", 1), ("reaction", -1)):
        if not (np.allclose(report[key]["force_n"], [0., 0., sign*force], atol=1.e-7, rtol=0) and
                np.allclose(report[key]["moment_nm"], [sign*moment, 0., 0.], atol=1.e-9, rtol=0)):
            raise ValueError("Reference force or moment does not match installed axes.")
    return dict(force_n=[0., 0., -force], moment_nm=[-moment, 0., 0.])


def receipt(view):
    data = view["preview"]["data"]
    report = view["report"]
    case = data["setup"]["case_name"]
    solved = sha256((view["root"]/"solution"/"report.json").read_bytes()).hexdigest()
    return dict(format="anvil-wing-reference-v1", case=case, order=data["setup"]["element_type"],
                expected_support=balance(report, case), measured_support=report["reaction"],
                input_sha256=view["preview"]["sha256"], solution_sha256=solved,
                mesh_sha256=digest([data["nodes"], data["cells"]]), materials=data["audit"]["cards"],
                probes_mm=fixture.SITES, energy_j=report["strain_energy_j"],
                members=report["parts"], connections=report["connections"])


def solve(kit, output, settings, *, wall_level=None):
    from functools import partial
    path, pin = _prepare_case(kit, settings, output, None, print, partial(fixture.mesh, wall_level=wall_level))
    view = study(path, solve_pin=pin, include_operators=True)
    record = receipt(view)
    (path/"reference.json").write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf8")
    return view


def replay(path):
    view = study(path, include_operators=True)
    record = json.loads((Path(path)/"reference.json").read_bytes())
    if digest(receipt(view)) != digest(record):
        raise ValueError("Reference identity or response changed.")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--replay", action="store_true", help="Verify one installed study in place")
    args = parser.parse_args()
    root = args.directory
    if args.replay:
        print(json.dumps(replay(root), indent=2))
        return
    root.mkdir(parents=True)
    pin = fixture.kit(root/"kit")
    for order in ("C3D4", "C3D10"):
        for case in ("shear", "couple"):
            v = solve(root/"kit", root/(case+"-"+order), reference(pin, case, order, 1))
            print(v["root"], v["report"]["reaction"])


if __name__ == "__main__":
    main()
