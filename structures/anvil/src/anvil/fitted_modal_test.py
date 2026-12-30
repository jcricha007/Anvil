"""Match real signed test shapes and same-polarity ring-down peaks to installed modes."""
import csv
import io
from types import SimpleNamespace
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from scipy.optimize import linear_sum_assignment

from . import fitted_modes
from .fitted_validation import locate_sensor
from .models import Record

HEADER = ("mode", "sensor", "member", "x_mm", "y_mm", "z_mm", "axis", "ordinate")
PEAKS = ("mode", "time_s", "amplitude")


class Comparison(Record):
    source: str = Field(min_length=1, max_length=512)
    specimen: str = Field(min_length=1, max_length=128)
    fixture: str = Field(min_length=1, max_length=512)
    provenance: Literal["manufactured", "measured"]
    count: int = Field(strict=True, ge=2, le=12)
    prestress_factor: FiniteFloat = Field(ge=-1.e4, le=1.e4)
    frequency_limit_pct: FiniteFloat = Field(gt=0., lt=100.)
    minimum_mac: FiniteFloat = Field(gt=0., le=1.)
    assumed_damping: FiniteFloat = Field(ge=0., lt=1.)
    damping_limit: FiniteFloat = Field(gt=0., lt=1.)
    shapes: str = Field(max_length=256*1024)
    peaks: str = Field(max_length=256*1024)

    @model_validator(mode="after")
    def validate_labels(self):
        if not all(s.strip() for s in (self.source, self.specimen, self.fixture)):
            raise ValueError("Identify the source, specimen and fixture.")
        return self


def rows(raw, header, limit):
    reader = csv.reader(io.StringIO(raw.lstrip("\ufeff")), strict=True)
    if tuple(next(reader, [])) != header:
        raise ValueError("Expected "+",".join(header))
    for i, row in enumerate(reader):
        if i >= limit or len(row) != len(header) or not all(s.strip() for s in row):
            raise ValueError("Incomplete or oversized test table.")
        yield [s.strip() for s in row]


def decay(samples):
    """Fit elapsed time and log amplitude against consecutive positive peak numbers."""
    if len(samples) < 4:
        raise ValueError("Supply at least four consecutive positive peaks per mode.")
    time, value = np.asarray(samples, dtype=float).T
    if (not np.isfinite([time, value]).all() or np.any(np.diff(time) <= 0.)
            or time[0] < 0. or np.any(value <= 0.)):
        raise ValueError("Peaks require finite, increasing times and positive amplitudes.")
    cycle = np.arange(len(time), dtype=float)
    cycle -= cycle.mean()
    period = float(cycle@(time-time[0])/(cycle@cycle))
    log = np.log(value)
    decrement = -float(cycle@log/(cycle@cycle))
    if not np.isfinite(period) or period <= 0 or decrement <= 0 or value[-1] >= value[0]:
        raise ValueError("The selected peaks must describe a decaying response.")
    timing = float(np.max(abs(np.diff(time)/period-1.)))
    scatter = float(np.max(abs(log-log.mean()+decrement*cycle)))
    if timing > .1 or scatter > .1:
        raise ValueError("Check skipped cycles, beating or noise in the selected peaks.")
    damping = decrement/np.hypot(2*np.pi, decrement)
    natural = 1./(period*np.sqrt(1.-damping**2))
    if not np.isfinite(natural):
        raise ValueError("Invalid decay frequency.")
    return dict(peak_count=len(samples), damped_hz=1./period, natural_hz=float(natural),
                damping_ratio=float(damping), maximum_period_error=timing, maximum_log_error=scatter)


def readings(cfg):
    modes, probes, peaks = {}, {}, {}
    for key, name, part, x, y, z, axis, value in rows(cfg.shapes, HEADER, 12*64):
        point = tuple(map(float, (x, y, z)))
        site = (part, point, axis)
        group = modes.setdefault(key, {})
        if (name in group or axis not in ("X", "Y", "Z") or not np.isfinite(point).all()
                or probes.setdefault(name, site) != site or not np.isfinite(float(value))):
            raise ValueError("Repeated sensor, changed position or invalid signed modal ordinate.")
        group[name] = float(value)
    if (not 1 <= len(modes) <= cfg.count or not 3 <= len(probes) <= 64
            or len(set(probes.values())) != len(probes) or any(g.keys() != probes.keys() for g in modes.values())):
        raise ValueError("Supply the same 3 to 64 distinct channels for every tested mode.")
    for key, time, value in rows(cfg.peaks, PEAKS, 4096):
        peaks.setdefault(key, []).append((time, value))
    if peaks.keys() != modes.keys():
        raise ValueError("Match the shape and decay mode labels.")
    return probes, modes, {k: decay(v) for k, v in peaks.items()}


def normalized(matrix):
    a = np.asarray(matrix, float)
    scale = np.max(abs(a), axis=1, keepdims=True)
    if not np.isfinite(scale).all() or np.any(scale == 0.):
        raise ValueError("A mode is invisible on this set of channels.")
    a = a/scale
    return a/np.linalg.norm(a, axis=1, keepdims=True)


def run(view, settings, progress):
    cfg = Comparison.model_validate(settings)
    probes, modes, signals = readings(cfg)
    members = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
    if any(name not in members for name, _, _ in probes.values()):
        raise ValueError("Unknown installed member on a test channel.")
    readers, predicted = [], []
    for label, (member, point, axis) in probes.items():
        row = SimpleNamespace(sensor=label, axis=axis, x_mm=point[0], y_mm=point[1], z_mm=point[2])
        readers.append(locate_sensor(view, members[member], row))

    def collect(xyz, mass, eigenvalue):
        predicted.append([read(xyz) for read in readers])

    result = fitted_modes.run(view, dict(count=cfg.count), progress, collect=collect,
                              prestress=cfg.prestress_factor)
    if len(predicted) != cfg.count:
        raise ValueError("Fewer verified model modes than requested.")
    actual = normalized([[g[k] for k in probes] for g in modes.values()])
    model = normalized(predicted)
    mac = np.clip((actual@model.T)**2, 0., 1.)
    pairs = []
    for r, c in zip(*linear_sum_assignment(-mac)):
        key = list(modes)[r]
        measured = signals[key]
        freq = result["modes"][c]["frequency_hz"]
        df = 100.*(freq/measured["natural_hz"]-1.)
        dz = cfg.assumed_damping-measured["damping_ratio"]
        runner = max(np.delete(mac[r], c).max(initial=0.), np.delete(mac[:, c], r).max(initial=0.))
        separation = min(abs(freq-p["frequency_hz"])/freq for j, p in enumerate(result["modes"]) if j != c)
        ambiguous = bool(mac[r, c]-runner < .05 or separation < 1.e-3)
        ok = bool(not ambiguous and mac[r, c] >= cfg.minimum_mac and
                  abs(df) <= cfg.frequency_limit_pct and abs(dz) <= cfg.damping_limit)
        sign = 1 if model[c]@actual[r] >= 0 else -1
        pairs.append(dict(test=key, predicted_mode=int(c+1), predicted_hz=float(freq), **measured,
                          frequency_error_pct=float(df), damping_error=float(dz),
                          mac=float(mac[r, c]), next_mac=float(runner), ambiguous=ambiguous,
                          nearest_mode_gap_pct=float(100.*separation),
                          shape_residual=dict(zip(probes, (sign*model[c]-actual[r]).tolist())),
                          relative_motion=result["modes"][c]["relative_motion"], within_bounds=ok))
    return dict(provenance=cfg.provenance, pairs=pairs, mac_matrix=mac.tolist(), test_order=list(modes),
                unmatched_modes=sorted(set(range(1, cfg.count+1))-{p["predicted_mode"] for p in pairs}),
                disposition=("measured within supplied bounds" if all(p["within_bounds"] for p in pairs)
                             else "review") if cfg.provenance == "measured" else "software check only")
