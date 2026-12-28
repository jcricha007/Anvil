"""Independent comparison to a retained, single-wall dimensional SU2 history."""
import json
import numpy as np

from .beam_archives import _bytes
from .fitted_case import digest


def vertex_totals(packet, origin):
    """The wall-normal load at each vertex uses one third of its incident faces."""
    t = np.asarray(packet["triangles"])
    x = np.asarray(packet["points_m"])[t]
    dp = np.asarray(packet["absolute_pressure_pa"])[t]-packet["reference_pressure_pa"]
    normal_area = .5*np.cross(x[:, 1]-x[:, 0], x[:, 2]-x[:, 0])
    loads = -normal_area[:, None, :]*dp[:, :, None]/3.
    return loads.sum(axis=(0, 1)), np.cross(x-origin, loads).sum(axis=(0, 1))


def compare_history(root, audit):
    """Only compare when the supplied reference, axes, origin and marker agree."""
    if not audit:
        return None
    if len(audit) != 1:
        return dict(unavailable="Single monitored marker required.")
    folder = root/"pressure"
    src = folder/"source"
    cfg = src/"inputs"/"case.cfg"
    csv = src/"native_case"/"history.csv"
    if not cfg.is_file() or not csv.is_file():
        return dict(unavailable="No retained SU2 configuration and history.")
    marker = audit[0]
    packet = json.loads(_bytes(folder/"pressure.json", 64*1024**2))
    if digest(packet) != marker["packet_sha256"]:
        raise ValueError("Pressure packet changed after load replay.")
    try:
        options = {}
        for line in _bytes(cfg, 4*1024**2).decode().splitlines():
            key, eq, value = line.partition("%")[0].partition("=")
            if eq:
                options[key.strip()] = value.strip()
        monitored = options["MARKER_MONITORING"].strip("() ").split(",")
        if (options["SOLVER"] != "EULER" or options["REF_DIMENSIONALIZATION"] != "DIMENSIONAL"
                or monitored != [packet["marker"]]
                or float(options["FREESTREAM_PRESSURE"]) != packet["reference_pressure_pa"]):
            return dict(unavailable="Incompatible reference, units or monitored wall.")
        length = float(options["REF_LENGTH"])
        ref = np.array([float(options["REF_ORIGIN_MOMENT_"+s]) for s in "XYZ"])
        lines = _bytes(csv, 32*1024**2).decode().strip().splitlines()
        keys = [s.strip(' \t"') for s in lines[0].split(",")]
        row = dict(zip(keys, map(float, lines[-1].split(",")), strict=True))
        scale = row["RefForce"]
        cf = np.array([row["CF"+s] for s in "xyz"])
        cm = np.array([row["CM"+s] for s in "xyz"])
        if (min(length, scale) <= 0. or not np.isfinite([*cf, *cm, *ref, scale, length]).all()):
            raise ValueError("Missing finite reference values.")
    except (KeyError, ValueError, IndexError):
        return dict(unavailable="Incompatible SU2 history or reference columns.")
    force, moment = vertex_totals(packet, ref)
    return dict(origin_m=ref.tolist(), history_force_n=(cf*scale).tolist(),
                history_moment_nm=(cm*length*scale).tolist(), vertex_force_n=force.tolist(),
                vertex_moment_nm=moment.tolist(), force_difference_n=float(np.linalg.norm(force-cf*scale)),
                moment_difference_nm=float(np.linalg.norm(moment-cm*scale*length)))
