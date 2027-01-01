"""Isolate mechanical and aerodynamic contributions on a retained linear solution."""
import numpy as np

from .fitted_case import Setup, read_kit
from .fitted_elasticity import wrench
from .fitted_flight import combined
from .fitted_mechanics import system, factor, expand, check_residual
from .fitted_study import _loads


def _compare(first, second, reference, label, floor, tolerance):
    scale = max(np.linalg.norm(first)+np.linalg.norm(second), np.linalg.norm(reference), floor)
    error = float(np.linalg.norm(first+second-reference)/scale)
    if not np.isfinite(error) or error > tolerance:
        raise ValueError(f"WHISPER {label} superposition failed ({error:.3g}).")
    return error


def run(view, settings, progress):
    data = view["preview"]["data"]
    setup = Setup.model_validate(data["setup"])
    if settings or not setup.flight or setup.free_flight:
        raise ValueError("Select a restrained solution with retained WHISPER pressure.")
    progress("Rechecking the retained WHISPER flight and structural loads separately")
    root, x, t = view["root"], view["x"], view["cells"]
    bodies = data["bodies"]
    pressure, receipts = combined(root, setup, x, t, bodies, np.zeros_like(x))
    expected = data["audit"]["sources"]["whisper"]
    if [r["packet_sha256"] for r in receipts] != [r["packet_sha256"] for r in expected]:
        raise ValueError("Pressure packet changed after preview.")
    mechanical, _ = _loads(root, setup.model_copy(update=dict(flight=None)), x, t, bodies,
                           view["operators"][0], read_kit(root/"kit"))
    errors = dict(load=_compare(mechanical, pressure, view["applied"], "load", 1.e-12, 1.e-9))
    K, free = system(view)
    solve = factor(K[free][:, free])
    origin = setup.origin_m

    def summary(load, motion, reaction):
        members = {b["name"]: float(np.linalg.norm(motion[b["start"]:b["end"]], axis=1).max()*1000)
                   for b in bodies}
        return dict(applied=wrench(x, load, origin), reaction=reaction, member_motion_mm=members)

    def response(name, load):
        progress("Solving "+name)
        rhs = np.pad(load.ravel(), (0, len(free)-load.size))
        u = expand(solve(rhs[free]), free)
        internal = K@u
        error = check_residual(internal, rhs, free)
        residual = internal-rhs
        residual[free] = 0.
        force = residual[:load.size].reshape(x.shape)
        motion = u[:load.size].reshape(x.shape)
        return motion, dict(summary(load, motion, wrench(x, force, origin)), free_residual=error)

    um, m = response("mechanical loads only", mechanical)
    up, p = response("pressure only", pressure)
    total = summary(view["applied"], view["u"], view["report"]["reaction"])
    errors["displacement"] = _compare(um, up, view["u"], "displacement", 1.e-15, 1.e-5)
    for key, floor in (("force_n", 1.e-6), ("moment_nm", 1.e-8)):
        a, b, c = [np.array(r["reaction"][key]) for r in (m, p, total)]
        # At zero resultant, scale cancellation noise to the absolute nodal load.
        scale = np.linalg.norm(mechanical, axis=1)+np.linalg.norm(pressure, axis=1)
        if key == "moment_nm":
            scale *= np.linalg.norm(x-origin, axis=1)
        errors["reaction_"+key] = _compare(a, b, c, key, max(floor, float(scale.sum())), 1.e-5)
    return dict(origin_m=origin, markers=receipts, footprint_checked=bool(setup.flight.footprints), mechanical=m, pressure=p, combined=total,
                relative_errors=errors)
