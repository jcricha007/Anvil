"""One retained WHISPER flight, one or more disjoint wall markers."""
from pathlib import Path

import numpy as np

from .airframe_load_path import capture_pressure
from .fitted_case import digest
from .fitted_pressure import transfer


def capture(source, root, flight):
    folder = Path(source).absolute()
    packet = capture_pressure(folder, root/"pressure", flight.markers[0], flight.reference_pa, lambda: None)
    if packet["marker"] != flight.markers[0] or packet["reference_pressure_pa"] != flight.reference_pa:
        raise ValueError("Use the captured marker first and match the bundle's opposing pressure.")


def packets(root, flight):
    from .whisper_guard import inspect_pressure, pressure_from_run
    from whisper.models import ConvergenceCriteria
    bundle = root/"pressure"
    first = inspect_pressure(bundle)
    if first["marker"] != flight.markers[0] or first["reference_pressure_pa"] != flight.reference_pa:
        raise ValueError("Captured marker or opposing pressure changed.")
    # Always require the standard release gates, including on older bundles
    # whose own convergence settings might be more permissive.
    if first.get("allow_initially_converged") or first["criteria"] != ConvergenceCriteria().model_dump(mode="json"):
        pressure_from_run(bundle/"source", flight.markers[0], flight.reference_pa)
    yield first
    for marker in flight.markers[1:]:
        extra = pressure_from_run(bundle/"source", marker, flight.reference_pa)
        if extra["source_run_id"] != first["source_run_id"]:
            raise ValueError("Combined wall markers must belong to one flight.")
        yield extra


def combined(root, setup, x, t, bodies, mechanical):
    flight = setup.flight
    combined_load = mechanical.copy()
    audits, seen, reached = [], set(), set()
    triangles = set()
    for packet in packets(root, flight):
        points = np.asarray(packet["global_point_ids"])
        faces = np.asarray(packet["triangles"])
        xyz = np.asarray(packet["points_m"], dtype=float)
        for corners in xyz[faces]:
            key = tuple(sorted(map(tuple, corners)))
            if key in triangles:
                raise ValueError("Overlapping WHISPER triangles with repeated geometry.")
            triangles.add(key)
        for face in np.sort(points[faces], axis=1):
            key = tuple(face)
            if key in seen:
                raise ValueError("Overlapping WHISPER markers would double-count a wall.")
            seen.add(key)
        forces, audit = transfer(packet, x, t, bodies, targets=flight.targets,
                gap=flight.max_gap_mm*.001, cosine=flight.minimum_cosine, origin=setup.origin_m)
        if getattr(flight, "footprints", None):
            from .surface_masks import check_packet
            audit["footprint"] = check_packet(packet, flight.footprints[packet["marker"]], audit["coverage"])
        combined_load += forces
        audit["packet_sha256"] = digest(packet)
        reached.update(name for name, v in audit["coverage"].items() if v["points"])
        audits.append(audit)
    expected = set(flight.targets) or {p["name"] for p in bodies if p["role"] in ("skin", "control_surface", "hatch")}
    if reached != expected:
        raise ValueError("No pressure coverage for "+", ".join(sorted(expected-reached)))
    return combined_load, audits
