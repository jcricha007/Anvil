"""Exchange installed displacements for checked WHISPER pressure bundles on a fixed topology."""
import argparse
import json
from pathlib import Path

import numpy as np
from pydantic import Field, FiniteFloat
from scipy import sparse
from scipy.sparse.linalg import lsmr

from .beam_archives import _bytes, _json
from .fitted_case import digest
from .fitted_feedback import interface, _window
from .fitted_study import study
from .general_fsi import GeneralFSISettings
from .models import Record


class Reply(Record):
    directory: str = Field(min_length=1, max_length=2048)
    request_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    packet_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class Plan(Record):
    directory: str = Field(min_length=1, max_length=2048)
    preview_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    length_mm: FiniteFloat = Field(gt=0.)
    settings: GeneralFSISettings
    replies: list[Reply] = Field(default_factory=list, max_length=49)


class WallMotion:
    """Area projection corrected to preserve virtual work for every nodal pressure field."""
    def __init__(self, wall):
        P, n, a = wall["P"], wall["normals"], wall["area"]
        weights = P.T@a
        if not np.all(weights > 0.):
            raise ValueError("Unused or invalid fluid vertices.")
        self.P, self.n, self.area = P, n, a
        self.average = sparse.diags(1./weights)@P.T@sparse.diags(a)
        self.mass = self.average@P
        self.work = sparse.hstack([self.average@sparse.diags(v)@P for v in n.T], format="csr")

    def __call__(self, sites):
        # A continuous P1 displacement alone need not conserve normal work at creases.
        def least(A, b):
            return lsmr(A, b, atol=1.e-13, btol=1.e-13, maxiter=250)[0]
        result = np.column_stack([least(self.mass, v) for v in (self.average@sites).T])
        rhs = self.average@np.sum(self.n*sites, axis=1)
        error = rhs-self.work@result.T.ravel()
        result += least(self.work, error).reshape(3, -1).T
        defect = float(np.max(abs(self.work@result.T.ravel()-rhs)))
        if not np.isfinite(result).all() or not defect <= 1.e-13+1.e-8*np.max(abs(sites)):
            raise ValueError("Nodal wall motion failed the pressure work check.")
        mismatch = np.linalg.norm(self.P@result-sites, axis=1)
        return result, dict(normal_work_defect_m=defect, max_projection_difference_m=float(mismatch.max()))


def physics(bundle, packet):
    src = Path(bundle)/"source"
    if packet.get("source_kind") == "slipstream":
        req = _json(_bytes(src/"whisper-inputs/request.json", 2*1024**2), "request")
        frame = _json(_bytes(src/"anvil-frame.json", 16384), "frame")
        return digest([req["config"], {k: frame.get(k) for k in ("rotation", "translation_m", "units", "gauge_zero_pa")}])
    from hashlib import sha256
    return sha256(_bytes(src/"inputs/case.cfg", 2*1024**2)).hexdigest()


def position_tolerance(original, target):
    amplitude = np.max(abs(target-np.asarray(original["points_m"])))
    return min(1.e-9, 1.e-12+1.e-3*amplitude)


def verify_reply(bundle, original, reference, expected, checkpoint):
    from .whisper_guard import inspect_pressure
    from .fsi_native import verify_deformation
    packet = inspect_pressure(bundle, checkpoint=checkpoint)
    for key in ("format", "schema_version", "source_kind", "marker", "reference_pressure_pa", "frame",
                "units", "normal_convention", "global_point_ids", "triangles", "criteria", "allow_initially_converged"):
        if packet.get(key) != original.get(key):
            raise ValueError("Returned wall identity or topology differs at "+key)
    if physics(bundle, packet) != expected["physics_sha256"]:
        raise ValueError("Changed fluid settings or coordinate frame.")
    target = np.asarray(expected["positions_m"])
    error = np.max(abs(target-np.asarray(packet["points_m"])))
    if not error <= position_tolerance(original, target):
        raise ValueError("The returned pressure wall missed the requested deformation.")
    if packet.get("source_kind") != "slipstream":
        verify_deformation(reference, _bytes(bundle/"source/inputs/mesh.su2"), packet["marker"], target)
    return packet


class AwaitingReply(Exception):
    pass


def exchange(plan, base, *, participant=None, checkpoint=lambda: None, progress=print):
    plan = Plan.model_validate(plan)
    base = Path(base)
    if participant and plan.replies:
        raise ValueError("Replay recorded bundles separately from a new participant run.")
    root = base/plan.directory
    view = study(root, include_operators=True, progress=progress)
    if view["preview"]["sha256"] != plan.preview_sha256 or "report" not in view:
        raise ValueError("Select the pinned solved installation.")
    wall = interface(view, include_wall=True)
    original = wall["packet"]
    bundle = root/"pressure"
    from whisper.models import ConvergenceCriteria
    if original.get("allow_initially_converged") or original["criteria"] != ConvergenceCriteria().model_dump(mode="json"):
        raise ValueError("Capture the reference with standard convergence criteria first.")
    pin = physics(bundle, original)
    reference = None if original.get("source_kind") == "slipstream" else _bytes(bundle/"source/inputs/mesh.su2")
    xyz = np.asarray(original["points_m"])
    tri = np.asarray(original["triangles"])
    length = plan.length_mm*.001
    project = WallMotion(wall)
    def evidence(packet):
        # Slipstream run_id is a folder name, which may repeat on separate machines.
        return packet.get("source_execution_sha256") or packet["source_capsule_receipt_sha256"]
    seen = {evidence(original)}
    exchanges = []
    common = dict(preview_sha256=plan.preview_sha256, baseline_packet_sha256=wall["packet_sha256"],
                  physics_sha256=pin, marker=plan.settings.region, settings=plan.settings.model_dump(mode="json"),
                  length_mm=plan.length_mm, units="SI", frame=original["frame"], flight_qualified=False)
    def normal(points):
        cell = points[tri]
        return np.cross(cell[:, 1]-cell[:, 0], cell[:, 2]-cell[:, 0])

    def fluid(points, directions, sites, pressure, iteration):
        if iteration == 1:
            return pressure
        motion, diagnostic = project(sites)
        if np.linalg.norm(motion, axis=1).max() > length*plan.settings.max_displacement_fraction:
            raise ValueError("Projected vertex motion exceeds the small-displacement limit.")
        target = xyz+motion
        axis = normal(xyz)
        if np.any(np.sum(axis*normal(target), axis=1) <= .1*np.sum(axis**2, axis=1)):
            raise ValueError("Returned motion would invert or collapse a wall triangle.")
        request = dict(**common, iteration=iteration, global_point_ids=original["global_point_ids"],
                       positions_m=target.tolist(), displacement_m=motion.tolist(),
                       previous_packet_sha256=exchanges[-1]["packet_sha256"] if exchanges else wall["packet_sha256"])
        key = digest(request)
        if participant:
            folder = Path(participant(request, key))
        elif len(plan.replies) < iteration-1:
            raise AwaitingReply(dict(status="awaiting_pressure", request=request, request_sha256=key,
                                     exchanges=exchanges, projection=diagnostic, flight_qualified=False))
        else:
            reply = plan.replies[iteration-2]
            if reply.request_sha256 != key:
                raise ValueError("Reply belongs to a different motion request.")
            folder = base/reply.directory
        returned = verify_reply(folder, original, reference, request, checkpoint)
        packet_pin = digest(returned)
        if not participant and packet_pin != reply.packet_sha256:
            raise ValueError("Returned pressure packet differs from the reviewed pin.")
        if evidence(returned) in seen:
            raise ValueError("Require a fresh producer run for each response.")
        seen.add(evidence(returned))
        exchanges.append(dict(iteration=iteration, request_sha256=key, packet_sha256=packet_pin,
                              source_run_id=returned["source_run_id"], execution_sha256=evidence(returned),
                              **diagnostic))
        return wall["P"]@(np.asarray(returned["absolute_pressure_pa"])-wall["reference_pa"])

    def restore():
        # Each external response must use absolute positions from the immutable checkpoint.
        if physics(bundle, original) != pin:
            raise ValueError("Fluid checkpoint changed.")
    try:
        result = _window(view, wall, plan.settings, length, fluid, restore, checkpoint, progress)
    except AwaitingReply as pending:
        return pending.args[0]
    if not participant and len(exchanges) != len(plan.replies):
        raise ValueError("Unused pressure replies after equilibrium.")
    from .whisper_guard import inspect_pressure
    if digest(inspect_pressure(bundle, checkpoint=checkpoint)) != wall["packet_sha256"]:
        raise ValueError("Reference pressure changed during exchange.")
    data = dict(**common, exchanges=exchanges, equilibrium=result, status="equilibrium_checks_passed")
    return dict(data=data, sha256=digest(data))


def append_reply(plan, base, request_path, bundle):
    """Bind one new producer bundle to an exact, independently regenerated motion."""
    from .whisper_guard import inspect_pressure
    old = _json(_bytes(request_path, 32*1024**2), "wall request")
    pending = exchange(plan, base)
    if (pending.get("status") != "awaiting_pressure" or not isinstance(old, dict)
            or old.get("status") != "awaiting_pressure"
            or old.get("request_sha256") != pending["request_sha256"]
            or digest(old.get("request")) != pending["request_sha256"]):
        raise ValueError("Select the current pending motion request.")
    updated = plan.model_dump(mode="json")
    for item in [updated, *updated["replies"]]:
        item["directory"] = str((base/item["directory"]).absolute())
    updated["replies"].append(dict(directory=str(bundle.absolute()), request_sha256=pending["request_sha256"],
                                   packet_sha256=digest(inspect_pressure(bundle))))
    exchange(updated, base)
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--append", nargs=2, type=Path, metavar=("REQUEST", "PRESSURE_BUNDLE"),
                        help="Validate the reply and write a new plan with absolute paths.")
    args = parser.parse_args()
    plan = Plan.model_validate(_json(_bytes(args.plan, 1024**2), "exchange plan"))
    base = args.plan.absolute().parent
    evidence = [base/v.directory for v in [plan, *plan.replies]]
    if args.append:
        evidence.append(args.append[1])
    if any(args.output.resolve().is_relative_to(path.resolve()) for path in evidence):
        raise ValueError("Place the exchange output outside retained evidence.")
    result = append_reply(plan, base, *args.append) if args.append else exchange(plan, base)
    with args.output.open("x", encoding="utf8") as f:
        json.dump(result, f, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
