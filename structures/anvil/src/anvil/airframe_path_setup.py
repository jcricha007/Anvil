"""Turn a reviewed panel or a prepared multi-body request into a path study."""
from hashlib import sha256
from pathlib import Path

from .airframe_load_path import PathLoads, run_path
from .airframe_path_mesh import WingPanel, panel_assembly
from .assemblies import BodyAcceleration, BondedAssemblyCase
from .beam_archives import _bytes
from .component_materials import assign_assembly


def vector(text):
    values = tuple(float(v.strip()) for v in text.split(","))
    if len(values) != 3:
        raise ValueError("Enter three comma-separated XYZ components.")
    return values


def build_inputs(fields, links, datum=None):
    """An idealized web can follow an inspected axis. Never infer a bonded tube."""
    if fields.get("helix_case") is not None:
        from .helix_connections import inputs
        if fields["whisper"] or fields["assembly"]:
            raise ValueError("Select a single source for the HELIX panel study.")
        return inputs(*fields["helix_case"], links if fields["foundry"] else None)
    if fields["assembly"]:
        base = BondedAssemblyCase.model_validate_json(_bytes(Path(fields["assembly"])))
        spars = [s.strip() for s in fields["spars"].split(",")]
        mounts = [s.strip() for s in fields["mounts"].split(",")]
        density = {}
    else:
        axis = dict(root_m=vector(fields["root"]), tip_m=vector(fields["tip"]))
        if datum:
            if sha256(_bytes(Path(datum["file"]), 512*1024**2)).hexdigest() != datum["sha256"]:
                raise ValueError("The HELIX STEP revision changed. Inspect the new geometry first.")
            member = datum["channel"]
            if not member["stock"]:
                raise ValueError("The selected channel has no spar stock.")
            start, end = member["start_m"], member["end_m"]
            if fields["reverse"]:
                start, end = end, start
            axis = dict(root_m=start, tip_m=end, spar_name=member["key"], datum_sha256=datum["sha256"])
        recipe = WingPanel(**axis, up=vector(fields["up"]),
            **{key+"_m": float(fields[key])/1000 for key in
               ("chord", "tip_chord", "clear_height", "skin", "web", "fitting_length")},
            spans=int(fields["spans"]), half_chord_cells=int(fields["half_chord_cells"]),
            thickness_cells=int(fields["thickness_cells"]))
        base = panel_assembly(recipe)
        spars, mounts = [recipe.spar_name], ["root_fitting"]
        density = {b.name: float(fields["density"]) for b in base.bodies} if fields["density"] else {}
    if fields["foundry"]:
        if not links:
            raise ValueError("No FOUNDRY component pins are available.")
        base = assign_assembly(base, links)
        density.update({name: card["density"] for name, card in links.items()})
    gravity, frame = vector(fields["gravity"]), vector(fields["frame"])
    if (any(gravity) or any(frame)) and set(density) != {b.name for b in base.bodies}:
        raise ValueError("Acceleration requires a density for every component. Pin the missing cards in FOUNDRY.")
    acc = (BodyAcceleration(density_kg_m3=density, gravity_m_s2=gravity, frame_m_s2=frame)
           if any(gravity) or any(frame) else None)
    if fields["whisper"] and not fields["source"]:
        raise ValueError("Choose WHISPER evidence or switch to uniform pressure.")
    settings = PathLoads(region=fields["region"], spars=spars, mounts=mounts,
        second_region=fields["second_region"] if fields["dual"] else None,
        second_pressure_pa=float(fields["second_pressure"]) if fields["dual"] and not fields["whisper"] else None,
        pressure_pa=None if fields["whisper"] else float(fields["pressure"]),
        acceleration=acc, point_node=int(fields["node"]) if fields["node"] else None,
        point_n=vector(fields["point"]),
        max_distance_m=float(fields["distance"])/1000 if fields["whisper"] else .0005)
    return base, settings


def study(fields, links, datum, preview_sha256, cancel_event):
    base, loads = build_inputs(fields, links, datum)
    if not fields["output"]:
        raise ValueError("Choose a retained studies folder.")
    return run_path(base, loads, fields["output"], source=fields["source"] if fields["whisper"] else None,
        second_source=fields["second_source"] if fields["whisper"] and fields["dual"] else None,
        second_marker=fields["second_marker"], marker=fields["marker"], reference=float(fields["reference"]) if fields["whisper"] else 0.,
        executable=fields["solver"] or None, cancel_event=cancel_event, preview_sha256=preview_sha256)
