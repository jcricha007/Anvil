"""Compare two independently captured WHISPER solver routes on one installed mesh."""
import argparse
import json
from pathlib import Path

import numpy as np
from pydantic import Field, FiniteFloat

from .beam_archives import _bytes, _json
from .fitted_case import Setup, digest
from .fitted_flight import packets
from .fitted_flights import Entry
from .fitted_pressure_review import run as audit
from .fitted_study import study
from .models import Record


class Limits(Record):
    velocity_m_s: FiniteFloat = Field(gt=0.)
    density_kg_m3: FiniteFloat = Field(gt=0.)
    extent_mm: FiniteFloat = Field(gt=0.)
    area_relative: FiniteFloat = Field(gt=0., lt=1.)
    volume_relative: FiniteFloat = Field(gt=0., lt=1.)
    force_n: FiniteFloat = Field(gt=0.)
    moment_nm: FiniteFloat = Field(gt=0.)
    nodal_load_l2_n: FiniteFloat = Field(gt=0.)
    motion_mm: FiniteFloat = Field(gt=0.)
    stress_pa: FiniteFloat = Field(gt=0.)


class Pair(Record):
    openfoam: Entry
    su2: Entry
    limits: Limits


def wind(source, solver, reference):
    if solver == "openfoam":
        config = _json(_bytes(source/"whisper-inputs/request.json", 2*1024**2), "request")["config"]
        frame = _json(_bytes(source/"anvil-frame.json", 16384), "frame")
        if config.get("flow_model") != "incompressible":
            raise ValueError("This comparison needs incompressible Slipstream with known density.")
        air = float(frame["gauge_zero_pa"])
        rho = float(config["rho"])
        velocity = float(config["wind_speed"])*np.asarray(frame["rotation"], float)[:, 0]
    else:
        from whisper.adapters.su2 import read_su2_config
        config = read_su2_config(source/"inputs/case.cfg")
        if (config.get("SOLVER") != "EULER" or config.get("FLUID_MODEL") != "IDEAL_GAS"
                or config.get("SYSTEM_MEASUREMENTS", "SI") != "SI"
                or config.get("FREESTREAM_OPTION") != "TEMPERATURE_FS"
                or float(config.get("SIDESLIP_ANGLE", 0)) != 0.):
            raise ValueError("Use SI ideal-gas SU2 Euler, freestream temperature and zero sideslip.")
        air = float(config["FREESTREAM_PRESSURE"])
        gamma, gas, temperature, mach = (float(config[k]) for k in
            ("GAMMA_VALUE", "GAS_CONSTANT", "FREESTREAM_TEMPERATURE", "MACH_NUMBER"))
        if not (gamma > 1. and gas > 0. and temperature > 0. and mach > 0.):
            raise ValueError("Invalid freestream properties.")
        rho = air/(gas*temperature)
        alpha = np.radians(float(config["AOA"]))
        velocity = mach*np.sqrt(gamma*gas*temperature)*np.array([np.cos(alpha), 0., np.sin(alpha)])
    if (not np.isfinite([*velocity, rho, air]).all() or rho <= 0. or np.linalg.norm(velocity) == 0.
            or air != reference or air <= 0.):
        raise ValueError("Require a finite flow and the same atmospheric and opposing pressure.")
    return dict(velocity_m_s=velocity.tolist(), density_kg_m3=rho, pressure_pa=air)


def surface(packet):
    x = np.asarray(packet["points_m"])
    t = np.asarray(packet["triangles"])
    edges = np.vstack([t[:, [k, (k+1)%3]] for k in range(3)])
    unique, times = np.unique(np.sort(edges, axis=1), return_counts=True, axis=0)
    if np.any(times != 2) or len(np.unique(edges, axis=0)) != 2*len(unique):
        raise ValueError("Compare complete, consistently oriented closed walls.")
    tri = x[t]
    vectors = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])/2
    areas = np.linalg.norm(vectors, axis=1)
    volume = float(np.sum((tri[:, 0]-x.mean(axis=0))*vectors)/3)
    if not volume > 0 or not np.isfinite(volume):
        raise ValueError("Require an outward closed wall enclosing positive volume.")
    return dict(bounds_m=[x.min(axis=0).tolist(), x.max(axis=0).tolist()],
                centroid_m=np.average(tri.mean(axis=1), axis=0, weights=areas).tolist(),
                volume_m3=volume, area_m2=float(areas.sum()))


def checked(entry, base, solver, progress):
    root = Path(base)/entry.directory
    view = study(root, include_operators=True, progress=progress)
    if view["preview"]["sha256"] != entry.preview_sha256 or "report" not in view:
        raise ValueError("Recheck the solved preview fingerprint.")
    data = view["preview"]["data"]
    setup = Setup.model_validate(data["setup"])
    if not setup.flight or len(setup.flight.markers) != 1 or setup.free_flight:
        raise ValueError("Use one complete wall on a restrained assembly.")
    packet = next(packets(root, setup.flight))
    kind = packet.get("source_kind", "su2")
    if (solver == "openfoam" and kind != "slipstream") or (solver == "su2" and kind not in ("su2", "windows_capsule")):
        raise ValueError("Solver route differs from the paired declaration.")
    fixed = setup.model_dump(mode="json")
    fixed.pop("case_name")
    fixed["flight"].pop("markers")
    pin = digest([fixed, data["audit"]["cards"], data["nodes"], data["cells"]])
    info = dict(label=entry.label, preview_sha256=entry.preview_sha256, packet_sha256=digest(packet),
                kind=kind, source_run_id=packet["source_run_id"], structure_sha256=pin,
                flow=wind(root/"pressure"/"source", solver, setup.flight.reference_pa),
                wall=surface(packet), audit=audit(view, {}, progress))
    return info, view


def compare(plan, base, progress=print):
    plan = Pair.model_validate(plan)
    condition = plan.openfoam.condition.strip()
    if not condition or condition != plan.su2.condition.strip():
        raise ValueError("Declare the same condition on both sides.")
    a, left = checked(plan.openfoam, base, "openfoam", progress)
    b, right = checked(plan.su2, base, "su2", progress)
    if a["structure_sha256"] != b["structure_sha256"]:
        raise ValueError("Structural mesh, material, support or pressure settings differ.")
    limits = plan.limits.model_dump()
    def delta(part, key):
        return np.subtract(a[part][key], b[part][key])
    def relative(key):
        return abs(float(delta("wall", key)))/max(a["wall"][key], b["wall"][key])
    checks = dict(velocity_m_s=float(np.linalg.norm(delta("flow", "velocity_m_s"))),
                  density_kg_m3=abs(float(delta("flow", "density_kg_m3"))),
                  extent_mm=1000.*float(max(np.max(abs(delta("wall", k))) for k in ("bounds_m", "centroid_m"))),
                  area_relative=relative("area_m2"), volume_relative=relative("volume_m3"))
    for key, value in checks.items():
        if not np.isfinite(value) or value > limits[key]:
            raise ValueError(f"Incompatible reference cases at {key}. Review axes, atmosphere and walls.")
    differences = {}
    for key in ("force_n", "moment_nm"):
        difference = np.subtract(a["audit"]["pressure"]["applied"][key], b["audit"]["pressure"]["applied"][key])
        differences[key] = difference.tolist()
        checks[key] = float(np.linalg.norm(difference))
    # The complete mechanical definition and structural mesh are identical.
    checks["nodal_load_l2_n"] = float(np.linalg.norm(left["applied"]-right["applied"]))
    motion = np.linalg.norm(left["u"]-right["u"], axis=1)*1000
    stress = abs(left["stress"]-right["stress"])
    checks.update(motion_mm=float(motion.max()), stress_pa=float(stress.max()))
    if not np.isfinite(list(checks.values())).all():
        raise ValueError("Nonfinite paired result.")
    outside = [key for key in checks if checks[key] > limits[key]]
    data = dict(condition=condition, openfoam=a, su2=b, limits=limits, errors=checks,
                openfoam_minus_su2=differences, peak_motion_node=int(motion.argmax()),
                peak_stress_difference_cell=int(stress.argmax()), outside_limits=outside,
                within_supplied_limits=not outside, flight_qualified=False)
    return dict(data=data, sha256=digest(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plan = Pair.model_validate(_json(_bytes(args.plan, 65536), "pair"))
    base = args.plan.absolute().parent
    if any(args.output.resolve().is_relative_to((base/v.directory).resolve()) for v in (plan.openfoam, plan.su2)):
        raise ValueError("Write the comparison outside the installed cases.")
    report = compare(plan, base)
    with args.output.open("x", encoding="utf8") as f:
        json.dump(report, f, indent=2, allow_nan=False)
    if not report["data"]["within_supplied_limits"]:
        raise SystemExit("Pressure or structural differences exceed supplied limits. Inspect the report.")


if __name__ == "__main__":
    main()
