"""Compare a directional card with independent deposited-material measurements."""
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import mean, stdev

from .io import case_digest

FIELDS = {
    "young_mpa": ("1", "2", "3"), "poisson": ("12", "13", "23"),
    "shear_modulus_mpa": ("12", "13", "23"),
    "tension_mpa": ("1", "2", "3"), "compression_mpa": ("1", "2", "3"),
    "shear_limit_mpa": ("12", "13", "23"),
}


def template(card):
    return dict(format="anvil-print-coupons-1", card_sha256=case_digest(card),
                step_sha256=card.step_sha256, conditions=card.conditions, source="",
                measurements=[dict(specimen="", property=k, axis=axis, value=None)
                              for k, axes in FIELDS.items() for axis in axes])


def compare(card, path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 2 << 20:
        raise ValueError("Choose a coupon record up to 2 MiB.")
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected one coupon record.")
    expected = template(card)
    if (set(data) != set(expected) or any(data[k] != expected[k] for k in
            ("format", "card_sha256", "step_sha256", "conditions"))):
        raise ValueError("Coupon assignment, card or conditioning changed. Review applicability.")
    if not isinstance(data["source"], str) or not data["source"].strip():
        raise ValueError("Identify the coupon test report or lot.")
    measurements = data["measurements"]
    if not isinstance(measurements, list) or not 1 <= len(measurements) <= 10000:
        raise ValueError("Include one or more coupon readings.")
    grouped = defaultdict(dict)
    for item in measurements:
        if not isinstance(item, dict) or set(item) != {"property", "axis", "specimen", "value"}:
            raise ValueError("Use one specimen, property, axis and reading per measurement.")
        key, axis = item["property"], item["axis"]
        value, specimen = item["value"], item["specimen"]
        if (not isinstance(key, str) or key not in FIELDS or axis not in FIELDS[key]
                or type(value) not in (float, int) or not math.isfinite(value)
                or (key != "poisson" and value <= 0)
                or not isinstance(specimen, str) or not specimen.strip()):
            raise ValueError("Invalid coupon axis, reading or specimen ID. Remove untested rows.")
        samples = grouped[key, axis]
        identifier = specimen.strip().casefold()
        if identifier in samples:
            raise ValueError("Duplicate coupon for this property and direction.")
        samples[identifier] = value
    rows, missing = [], []
    for key, directions in FIELDS.items():
        for i, axis in enumerate(directions):
            values = list(grouped[key, axis].values())
            if not values:
                missing.append(f"{key} {axis}")
                continue
            nominal, avg = getattr(card, key)[i], mean(values)
            strength = key in ("tension_mpa", "compression_mpa", "shear_limit_mpa")
            rows.append(dict(property=key, axis=axis, count=len(values), card=nominal,
                             mean=avg, minimum=min(values), maximum=max(values),
                             stdev=stdev(values) if len(values) > 1 else None,
                             card_minus_mean=nominal-avg,
                             difference_pct=100*(nominal-avg)/abs(avg) if avg else None,
                             above_sample_minimum=nominal > min(values) if strength else None))
    return dict(source=data["source"], coupon_sha256=sha256(raw).hexdigest(),
                card_sha256=case_digest(card), step_sha256=card.step_sha256,
                properties=rows, missing=missing, complete=not missing,
                scope="Measured property comparison only. Coverage does not establish statistical allowables.")
