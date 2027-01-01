"""Temperature readings on installed members and independent joint coupons."""
from typing import Literal
from types import SimpleNamespace

import numpy as np
from pydantic import Field, FiniteFloat

from .fitted_environment import Environment, solve
from .fitted_heat import Positive
from .fitted_validation import locate_sensor
from .models import Record


class Reading(Record):
    sensor: str = Field(min_length=1)
    member: str
    point_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    step: int = Field(strict=True, ge=0)
    temperature_k: Positive
    uncertainty_k: FiniteFloat = Field(ge=0.)


class Coupon(Record):
    specimen: str = Field(min_length=1)
    heat_w: Positive
    drop_k: Positive
    uncertainty_w_k: FiniteFloat = Field(ge=0.)


class Check(Record):
    environment: Environment
    provenance: Literal["manufactured", "measured"]
    specimen: str = Field(min_length=1)
    source: str = Field(min_length=1)
    temperature_limit_k: Positive
    conductance_limit_pct: Positive
    readings: list[Reading] = Field(min_length=1, max_length=4096)
    joints: dict[str, Coupon]


def run(view, settings, progress):
    cfg = Check.model_validate(settings)
    env = cfg.environment
    if not cfg.specimen.strip() or not cfg.source.strip():
        raise ValueError("Identify the specimen and instrument source.")
    if cfg.joints.keys() != env.conductance_w_k.keys():
        raise ValueError("Supply an independent coupon per joint.")
    joints = {}
    for name, row in cfg.joints.items():
        if not row.specimen.strip() or row.specimen.strip().casefold() == cfg.specimen.strip().casefold():
            raise ValueError("Use independent joint coupons.")
        measured = row.heat_w/row.drop_k
        predicted = env.conductance_w_k[name]
        bound = 100*(abs(predicted-measured)+row.uncertainty_w_k)/measured
        if not np.isfinite([measured,bound]).all():
            raise ValueError("Invalid coupon heat or temperature drop.")
        joints[name] = dict(measured_w_k=measured, configured_w_k=predicted, bound_pct=bound,
                            within_bounds=bound <= cfg.conductance_limit_pct)
    parts = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
    sites, readers, steps = {}, {}, {}
    for r in cfg.readings:
        name = r.sensor.strip().casefold()
        key = (r.member,r.point_mm)
        batch = steps.setdefault(r.step,{})
        if (not name or r.member not in parts or name in batch or sites.setdefault(name,key) != key
                or r.step > env.steps or (env.steps and not r.step)):
            raise ValueError("Invalid measurement step, member or repeated or moved sensor.")
        if name not in readers:
            x,y,z = r.point_mm
            sensor = SimpleNamespace(sensor=name, x_mm=x, y_mm=y, z_mm=z, axis="X")
            readers[name] = locate_sensor(view, parts[r.member], sensor, scalar=True)
        batch[name] = r
    if env.steps and (len(steps) < 2 or env.steps not in steps):
        raise ValueError("Include at least two transient steps including the final one.")
    rows = []
    for i,(temp, _, _, audit) in enumerate(solve(view,env,progress),1):
        for name,r in steps.get(i if env.steps else 0,{}).items():
            predicted = readers[name](temp)
            error = predicted-r.temperature_k
            rows.append(dict(sensor=r.sensor, step=r.step, time_s=audit["time_s"],
                             predicted_k=predicted, error_k=error,
                             within_bounds=abs(error)+r.uncertainty_k <= cfg.temperature_limit_k))
    if len(rows) != len(cfg.readings):
        raise ValueError("Incomplete thermal history.")
    passed = all(x["within_bounds"] for x in [*rows,*joints.values()])
    state = "within supplied bounds" if passed else "review"
    return dict(readings=rows, joints=joints, within_bounds=passed,
                disposition=state if cfg.provenance=="measured" else "software check only")
