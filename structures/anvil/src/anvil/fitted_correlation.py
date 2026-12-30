"""Freeze one signed coupon branch before evaluating separate hardware and sensors."""
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat

from . import fitted_validation
from .fitted_case import digest
from .models import Record


class Fixture(Record):
    joint: str = Field(min_length=1)
    source: str = Field(min_length=1)
    hardware_revision: str = Field(min_length=1)
    material_lot: str = Field(min_length=1)
    geometry_and_layup: str = Field(min_length=1)
    temperature_c: FiniteFloat
    preload_n: FiniteFloat = Field(ge=0)
    fixture_n_mm: FiniteFloat = Field(gt=0)
    axis: Literal["X", "Y", "Z"]
    direction: Literal[-1, 1]
    force_uncertainty_n: FiniteFloat = Field(gt=0)
    travel_uncertainty_mm: FiniteFloat = Field(gt=0)
    limit_n: FiniteFloat = Field(gt=0)
    provenance: Literal["manufactured", "measured"]


class Trace(Record):
    specimen: str = Field(min_length=1)
    # External force, signed crosshead travel. Use the initial linear segment for fitting.
    travel_force: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=4096)


def _trace(settings, fixture):
    trace = Trace.model_validate(settings)
    travel, force = np.asarray(trace.travel_force).T
    corrected = travel-force/fixture.fixture_n_mm
    if not trace.specimen.strip():
        raise ValueError("Record the specimen identity.")
    if (min(force*fixture.direction) <= fixture.force_uncertainty_n or
            min(corrected*fixture.direction) <= fixture.travel_uncertainty_mm or
            min(np.diff(corrected)*fixture.direction) <= 0 or not np.isfinite(corrected).all()):
        raise ValueError("Use one signed, zero-corrected loading branch with increasing joint travel.")
    return trace, corrected, force


def fit(view, settings, progress):
    f = Fixture.model_validate(settings["fixture"])
    if any(isinstance(v, str) and not v.strip() for v in f.model_dump().values()):
        raise ValueError("Record the source and specimen conditions.")
    rows = view["preview"]["data"]["audit"]["connectors"]
    match = [r for r in rows if r["label"] == f.joint]
    if len(match) != 1 or match[0]["kind"] not in ("adhesive", "scheduled", "drilled"):
        raise ValueError("Select one bonded or fixed-stiffness fastener joint.")
    trace, d, force = _trace(settings["fit"], f)
    if min(np.diff(force)*f.direction) <= 0 or not d@d > 0:
        raise ValueError("Select a monotonic pre-slip calibration segment.")
    k = float(d@force/(d@d))
    if not 0 < k < np.inf:
        raise ValueError("Invalid calibration stiffness.")
    result = dict(baseline=view["preview"]["sha256"], fixture=f.model_dump(), fit=trace.model_dump(),
                  connector_kind=match[0]["kind"], configured_n_mm=match[0]["stiffness_n_m"]/1000.,
                  stiffness_n_mm=k, range_mm=[float(d.min()), float(d.max())],
                  fit_residual_n=(k*d-force).tolist(), status="uncorrelated")
    return dict(result, frozen_sha256=digest(result))


def check(view, settings, progress):
    prior = settings["frozen"]
    if digest(prior) != digest(fit(view, prior, progress)):
        raise ValueError("Calibration or baseline changed. Freeze a new fit.")
    f = Fixture.model_validate(settings["fixture"])
    if f.model_dump() != prior["fixture"]:
        raise ValueError("Fixture, loading axis or hardware revision changed.")
    trace, travel, force = _trace(settings["check"], f)
    if (trace.specimen.strip().casefold() == prior["fit"]["specimen"].strip().casefold()
            or digest(trace.travel_force) == digest(prior["fit"]["travel_force"])):
        raise ValueError("Use an independent check specimen and trace.")
    low, high = prior["range_mm"]
    if travel.min() < low or travel.max() > high:
        raise ValueError("Stay in the frozen travel range.")
    k = prior["stiffness_n_mm"]
    predicted = k*travel
    # Worst-case bounds for instrumentation, including the force term in the fixture correction.
    uncertainty = (1+k/f.fixture_n_mm)*f.force_uncertainty_n+k*f.travel_uncertainty_mm
    residual = predicted-force
    onset = np.flatnonzero((residual*f.direction-uncertainty) > f.limit_n)
    configured = prior["configured_n_mm"]
    bound = (1+configured/f.fixture_n_mm)*f.force_uncertainty_n+configured*f.travel_uncertainty_mm
    reference = configured*travel-force
    sensors = fitted_validation.run(view, dict(source=f.source, fixture=f.hardware_revision,
                                               readings=settings["readings"]), progress)
    pair = sensors["readings"]
    if (len(pair) != 2 or len({r["sensor"].strip().casefold() for r in pair}) != 2
            or any(r["specimen"] != trace.specimen or r["axis"] != f.axis for r in pair)):
        raise ValueError("Use two distinct check sensors with the agreed specimen and axis.")
    delta = np.array([pair[1][c]-pair[0][c] for c in ("x_mm", "y_mm", "z_mm")])
    spacing = float(np.linalg.norm(delta))
    if spacing <= 0 or abs(delta["XYZ".index(f.axis)]) > 1.e-6:
        raise ValueError("Place sensors a known distance apart perpendicular to the sensing axis.")
    def slope(field):
        return (pair[1][field]-pair[0][field])/spacing
    angle = slope("predicted_mm")-slope("measured_mm")
    acceptable = (np.max(abs(residual))+uncertainty <= f.limit_n and
                  np.max(abs(reference))+bound <= f.limit_n and sensors["within_tolerance"] == 2)
    return dict(frozen_sha256=prior["frozen_sha256"], corrected_mm=travel.tolist(),
                fitted_residual_n=residual.tolist(), configured_residual_n=reference.tolist(),
                fitted_bound_n=uncertainty, configured_bound_n=bound,
                possible_slip_mm=float(travel[onset[0]]) if len(onset) else None, sensors=sensors,
                rotation_error_rad=angle, measured_rotation_rad=slope("measured_mm"),
                predicted_rotation_rad=slope("predicted_mm"),
                status="manufactured" if f.provenance == "manufactured" else
                       ("within supplied bounds" if acceptable else "review"),
                within_bounds=bool(acceptable))
