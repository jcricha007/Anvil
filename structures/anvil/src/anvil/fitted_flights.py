"""Compare independently solved installed pressures with one variable family at a time."""
import argparse
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, model_validator

from .beam_archives import _bytes
from .fitted_case import Setup, digest
from .fitted_flight import packets
from .fitted_pressure_review import run as audit
from .fitted_study import study
from .models import Record
from .flight_controls import Controls, validate_controls, check_flow


class Entry(Record):
    controls: Controls | None = None
    label: str = Field(min_length=1, max_length=80)
    condition: str = Field(min_length=1, max_length=256)
    directory: str = Field(min_length=1, max_length=2048)
    preview_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Plan(Record):
    mode: Literal["envelope", "structure", "fluid", "domain"]
    cases: list[Entry] = Field(min_length=2, max_length=32)

    @model_validator(mode="after")
    def verify(self):
        for key in ("label", "preview_sha256"):
            values = {getattr(c, key).strip().casefold() for c in self.cases}
            if "" in values or len(values) != len(self.cases):
                raise ValueError("Use distinct nonblank case labels and preview pins.")
        names = {c.condition.strip().casefold() for c in self.cases}
        if "" in names or len(names) != (len(self.cases) if self.mode == "envelope" else 1):
            raise ValueError("Use different conditions for an envelope and one condition for refinement.")
        validate_controls(self.mode,self.cases)
        return self


def compare(plan, base, progress=print):
    plan = Plan.model_validate(plan)
    signatures, varied, rows = set(), set(), []
    for item in plan.cases:
        root = Path(base)/item.directory
        view = study(root, include_operators=True, progress=progress)
        if view["preview"]["sha256"] != item.preview_sha256 or "report" not in view:
            raise ValueError("A flight result changed or is unsolved. Review its preview pin.")
        data = view["preview"]["data"]
        setup = Setup.model_validate(data["setup"])
        if not setup.flight or setup.free_flight:
            raise ValueError("Use a restrained installed solution with retained pressure.")
        fixed = setup.model_dump(mode="json")
        fixed.pop("case_name")
        if plan.mode == "structure":
            for key in ("size_mm", "focus", "refinement"):
                fixed.pop(key)
        recipe = digest([fixed, data["audit"]["cards"]])
        structural = digest([data["nodes"], data["cells"]])
        routes, surfaces, pins, sources = [], [], [], []
        for packet in packets(root, setup.flight):
            routes.append(packet.get("source_kind", "su2"))
            surfaces.append(digest([packet["points_m"], packet["triangles"]]))
            pins.append(digest(packet))
            sources.append(packet["source_run_id"])
        # Compare one solver family at a time. Both mesh studies retain the input declaration.
        signatures.add(digest([recipe, routes, structural if plan.mode != "structure" else None,
                               pins if plan.mode == "structure" else None,
                               surfaces if plan.mode in ("domain", "envelope") else None]))
        if len(signatures) != 1:
            raise ValueError("Mixed configuration, solver or fixed mesh. Isolate a single source of variation.")
        flow = None
        if item.controls:
            flow = check_flow(root,routes[0],setup.flight.reference_pa,item.controls)
        if item.controls and plan.mode in ("domain","fluid"):
            varied.add(item.controls.volume_mesh_sha256)
        else:
            varied.add(digest(structural if plan.mode == "structure" else surfaces if plan.mode == "fluid" else pins))
        record = audit(view, {}, progress)
        members = {}
        for b in data["bodies"]:
            name = b["name"]
            cell = b["first"]+int(np.argmax(view["stress"][b["first"]:b["stop"]]))
            xyz = view["x"][view["cells"][cell, :4]].mean(axis=0)
            members[name] = dict(peak_pa=float(view["stress"][cell]), peak_cell=cell,
                                 peak_centre_mm=(xyz*1000).tolist(),
                                 motion_mm=record["combined"]["member_motion_mm"][name])
        rows.append(dict(label=item.label, declared_condition=item.condition, preview_sha256=item.preview_sha256,
                         structural_mesh=structural, pressure_meshes=surfaces, routes=routes, packets=pins,
                         source_runs=sources, members=members, retained_flow=flow,
                         controls=item.controls.model_dump(mode="json") if item.controls else None, **record))
    if len(varied) != len(rows):
        raise ValueError("Duplicate pressure or mesh in the requested comparison.")
    envelope = {}
    for name in rows[0]["members"]:
        envelope[name] = {}
        for key in ("motion_mm", "peak_pa"):
            case = max(rows, key=lambda r: r["members"][name][key])
            envelope[name][key] = dict(label=case["label"], value=case["members"][name][key])
    data = dict(mode=plan.mode, cases=rows, governing=envelope, flight_qualified=False,
                condition_source=("retained wind and reviewer controls" if plan.cases[0].controls
                                  else "reviewer declaration"), fixed_sha256=signatures.pop())
    return dict(data=data, sha256=digest(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plan = Plan.model_validate_json(_bytes(args.plan, 1024**2))
    root = args.plan.absolute().parent
    if any(args.output.resolve().is_relative_to((root/c.directory).resolve()) for c in plan.cases):
        raise ValueError("Write the comparison outside every retained case.")
    result = compare(plan, root)
    payload = json.dumps(result, indent=2, allow_nan=False)
    with args.output.open("x", encoding="utf8") as f:
        f.write(payload)


if __name__ == "__main__":
    main()
