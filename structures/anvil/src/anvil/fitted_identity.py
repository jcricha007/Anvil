"""Bind study inputs to a reviewed mesh and retain distinct load and modal identities."""
import argparse
import json
from pathlib import Path

import numpy as np

from .beam_archives import _bytes
from .fitted_case import Setup, digest, read_kit, source_cards


def identities(view):
    data = view["preview"]["data"]
    cfg, audit = data["setup"], data["audit"]
    mesh = digest([data["nodes"], data["cells"], data["bodies"]])
    kit = read_kit(view["root"]/"kit")
    source = source_cards(kit)
    members = {}
    for part, card in audit["cards"].items():
        ref = None
        if part in cfg.get("card_evidence", {}):
            ref = cfg["card_evidence"][part]["ref"]
        elif part not in cfg.get("overrides", {}):
            ref = (source.get(part, {}).get("foundry") or {}).get("ref")
        members[part] = dict(id=ref["id"] if ref else card["name"],
                             revision=ref["revision"] if ref else digest(card),
                             source="FOUNDRY" if ref else "local properties",
                             evidence=ref, axes="isotropic / installed XYZ", properties=card)
    mass_items = audit["sources"].get("equipment", {}).get("applied", [])
    mass = digest([mesh, {k: c["density_kg_m3"] for k, c in audit["cards"].items()},
                   [(m["name"], m["mass_kg"], m["cg_m"]) for m in mass_items], cfg.get("equipment")])
    stiffness = digest([mesh, kit["step_sha256"], members, audit["connectors"],
                        {k: cfg.get(k) for k in ("supports", "interfaces", "seats", "bond_modulus_pa",
                                                 "fastener_n_m", "distributed_bond", "distributed_bearing")}])
    loads = digest([cfg.get("origin_m"), audit["sources"], audit["total"],
                    {k: cfg.get(k) for k in ("events", "gravity", "frame", "forces_n", "flight", "free_flight")}])
    response = digest([stiffness, mass, loads])
    return dict(mesh=mesh, members=members, stiffness=stiffness, mass=mass, loads=loads,
                static=response, modes=digest([mass, stiffness]), buckling=digest([response, stiffness]))


def rebuild(directory, output, documents, *, pin=None, report=None, progress=print):
    """Bind complete FOUNDRY documents to a fresh solve on the identical mesh."""
    from .fitted_sections import material_record
    from .fitted_study import _prepare_case, study
    root = Path(directory).absolute()
    if Path(output).resolve().is_relative_to(root.resolve()):
        raise ValueError("Choose a new location outside the source study.")
    view = study(root, progress=progress)
    data = view["preview"]["data"]
    if ("report" not in view or pin and pin != view["preview"]["sha256"] or
            report and report != digest(json.loads(_bytes(root/"solution/report.json", 32*1024**2)))):
        raise ValueError("Select the original solved baseline.")
    source = source_cards(read_kit(root/"kit"))
    cfg = Setup.model_validate(data["setup"])
    if not documents or not documents.keys() <= data["audit"]["cards"].keys():
        raise ValueError("Assign at least one complete card to a known member.")
    for name, doc in documents.items():
        cfg.overrides[name], ref = material_record(doc, source.get(name, {}))
        cfg.card_evidence[name] = dict(ref=ref, document=doc)

    def parent_mesh(*args, **kwargs):
        chunks, ids, bodies = [], [], []
        offset = 0
        for b in data["bodies"]:
            body = b.copy()
            corner_end = body.pop("corner_end", b["end"])
            nodes = view["x"][b["start"]:corner_end]
            chunks.append(nodes)
            ids.append(view["cells"][b["first"]:b["stop"], :4]-b["start"]+offset)
            bodies.append(dict(body, start=offset, end=offset+len(nodes)))
            offset += len(nodes)
        return np.vstack(chunks), np.vstack(ids).astype(np.int32), bodies

    pressure = root/"pressure" if cfg.flight else None
    path, new_pin = _prepare_case(root/"kit", cfg, output, pressure, progress, parent_mesh)
    review = study(path, progress=progress)
    current = review["preview"]["data"]
    if any(data[k] != current[k] for k in ("nodes", "cells")):
        raise ValueError("Mesh changed in material rebuild. Do not compare these trials.")
    return study(path, solve_pin=new_pin, progress=progress, include_operators=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("cards", type=Path, help="JSON object mapping member names to FOUNDRY documents")
    args = parser.parse_args()
    result = rebuild(args.directory, args.output, json.loads(_bytes(args.cards, 16*1024**2)))
    print(result["root"])
    print(json.dumps(identities(result), indent=2))


if __name__ == "__main__":
    main()
