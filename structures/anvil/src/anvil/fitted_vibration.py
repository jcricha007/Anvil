"""Linear damped response to a fixed installed load pattern and cross-mesh comparisons."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pydantic import Field, FiniteFloat
from scipy.optimize import linear_sum_assignment

from . import fitted_modes
from .fitted_validation import sensor
from .models import Record


class Sweep(Record):
    count: int = Field(ge=1, le=12, strict=True)
    damping_ratio: FiniteFloat = Field(gt=0., lt=1.)
    frequencies_hz: list[FiniteFloat] = Field(min_length=1, max_length=256)
    scale: FiniteFloat = Field(gt=0., le=1.e4)


def run(view, settings, progress):
    cfg = Sweep.model_validate(settings)
    f = np.array(cfg.frequencies_hz)
    if f[0] < 0 or f[-1] > 1.e8 or np.any(np.diff(f) <= 0):
        raise ValueError("Enter increasing frequencies in Hz from 0 to 1e8.")
    shapes, coefficients = [], []
    def collect(xyz, mass, eigenvalue):
        shapes.append(xyz.ravel().copy())
        force = float(np.sum(xyz*view["applied"]))
        coefficients.append(force/(mass*eigenvalue))
    modal = fitted_modes.run(view, dict(count=cfg.count), progress, collect=collect)
    natural = np.array([m["frequency_hz"] for m in modal["modes"]])
    vectors = np.array(shapes).T
    static = vectors@coefficients
    load = view["applied"].ravel()
    capture = float(load@static/(load@view["u"].ravel()))
    if not np.isfinite(capture) or not -1.e-8 <= capture <= 1.00001:
        raise ValueError("Modal reconstruction is inconsistent with the static baseline.")
    rows = []
    bodies = view["preview"]["data"]["bodies"]
    for freq in f:
        ratio = freq/natural
        response = cfg.scale*np.asarray(coefficients)/(1-ratio**2+2j*cfg.damping_ratio*ratio)
        field = (vectors@response).reshape(-1, 3)
        # Largest displacement norm over phase, including elliptical particle motion.
        peak = 1000*np.sqrt((np.sum(abs(field)**2, axis=1)+abs(np.sum(field**2, axis=1)))/2)
        ix = int(peak.argmax())
        axis = int(np.abs(field[ix]).argmax())
        rows.append(dict(hz=float(freq), peak_mm=float(peak[ix]), peak_node=ix,
                         phase_axis="XYZ"[axis], phase_deg=float(np.angle(field[ix, axis], deg=True)),
                         members_mm={b["name"]: float(peak[b["start"]:b["end"]].max()) for b in bodies}))
    warnings = []
    if capture < .95:
        warnings.append("Less than 95% static compliance recovered. Increase the mode count.")
    if f[-1] >= natural[-1]:
        warnings.append("Sweep reaches or exceeds the last retained mode. Check truncation.")
    if not all(np.isfinite(row["peak_mm"]) for row in rows):
        raise ValueError("Nonfinite modal response.")
    return dict(modal=modal, static_compliance_fraction=capture, warnings=warnings, samples=rows,
                largest_sample=max(rows, key=lambda r: r["peak_mm"]))


def match(previous, current):
    """Optimal assignment on fixed, signed XYZ probe samples. Flag ambiguous pairs."""
    a, b = np.asarray(previous), np.asarray(current)
    if a.ndim != 2 or a.shape != b.shape or not len(a) or not np.isfinite([a, b]).all():
        raise ValueError("Require equal finite modal samples.")
    scale = np.outer(np.linalg.norm(a, axis=1), np.linalg.norm(b, axis=1))
    if not np.all(scale > 0):
        raise ValueError("A mode is invisible at the probes.")
    mac = np.clip((a@b.T/scale)**2, 0., 1.)
    i, j = linear_sum_assignment(-mac)
    pairs = []
    for r, c in zip(i, j):
        other = max(np.delete(mac[r], c).max(initial=0.), np.delete(mac[:, c], r).max(initial=0.))
        pairs.append(dict(previous=int(r+1), current=int(c+1), mac=float(mac[r, c]),
                          ambiguous=bool(mac[r, c] < .90 or mac[r, c]-other < .05)))
    return pairs


def comparison(views, probes, count, progress=print):
    from .fitted_case import digest
    rows = []
    baseline = previous = None
    for view in views:
        data = view["preview"]["data"]
        setup = {k: v for k, v in data["setup"].items()
                 if k not in {"size_mm", "element_type", "refinement", "focus", "skin_probe"}}
        identity = digest([setup, data["audit"]["cards"],
                           [item["packet_sha256"] for item in data["audit"]["sources"].get("whisper", [])]])
        if baseline and identity != baseline:
            raise ValueError("Compare the same material, joints, loading and pressure field.")
        baseline = identity
        members = {b["name"]: b for b in data["bodies"]}
        shapes = []
        def collect(xyz, mass, eigenvalue):
            sample = []
            for label, (name, point) in probes.items():
                for axis in "XYZ":
                    r = SimpleNamespace(sensor=label, axis=axis, x_mm=point[0], y_mm=point[1], z_mm=point[2])
                    sample.append(sensor(dict(view, u=xyz), members[name], r))
            shapes.append(sample)
        modes = fitted_modes.run(view, dict(count=count), progress, collect=collect)
        buckling = fitted_modes.run(view, dict(count=count), progress, buckling=True)
        rows.append(dict(preview=view["preview"]["sha256"], nodes=len(view["x"]),
                         static_max_mm=view["report"]["max_displacement_m"]*1000,
                         modes=modes, buckling=buckling, probe_vectors=shapes,
                         matches=match(previous, shapes) if previous is not None else []))
        previous = shapes
    if len(rows) < 2 or len(set(r["preview"] for r in rows)) != len(rows):
        raise ValueError("Select at least two distinct reviewed solutions.")
    return dict(probes_mm=probes, levels=rows)


def main():
    from .fitted_study import study
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+", type=Path)
    parser.add_argument("--probes", type=Path, required=True)
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    views = (study(folder, include_operators=True) for folder in args.cases)
    record = comparison(views, json.loads(args.probes.read_bytes()), args.count)
    with args.output.open("x", encoding="utf8") as f:
        json.dump(record, f, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
