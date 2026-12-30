"""Named linear combinations, retaining a common stiffness and mesh."""
import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .models import Record
from .fitted_elasticity import tangent, wrench
from .fitted_conditions import free_solve, relieve
from .fitted_mechanics import system, expand, factor, check_residual
from .fitted_case import Setup, read_kit
from .fitted_study import _loads
from .fitted_verification import element_fields


class Combination(Record):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f\x7f]+$")
    acceleration: FiniteFloat = Field(default=1, ge=-100, le=100)
    member_forces: FiniteFloat = Field(default=1, ge=-100, le=100)
    events: FiniteFloat = Field(default=1, ge=-100, le=100)
    pressure: FiniteFloat = Field(default=1, ge=-100, le=100)
    individual_events: dict[int, FiniteFloat] = Field(default_factory=dict, max_length=64)

    @model_validator(mode="after")
    def valid(self):
        if self.name.strip() != self.name or any(abs(f) > 100 for f in self.individual_events.values()):
            raise ValueError("Check case name and event factors.")
        return self


class Campaign(Record):
    cases: list[Combination] = Field(min_length=1, max_length=32)


def scaled(v, f):
    return tuple(float(x*f) for x in v)


def run(view, settings, progress):
    cases = Campaign.model_validate(settings).cases
    if len({c.name.casefold() for c in cases}) != len(cases):
        raise ValueError("Give each combination a unique name.")
    data = view["preview"]["data"]
    cfg = Setup.model_validate(data["setup"])
    root, bodies = view["root"], data["bodies"]
    x, t = view["x"], view["cells"]
    cards = view["operators"][0]
    kit = read_kit(root/"kit")

    def mechanical(c):
        if set(c.individual_events)-set(range(1, len(cfg.events)+1)):
            raise ValueError("Individual event indices start at 1 in Loads order.")
        trial = cfg.model_copy(deep=True)
        trial.flight = None
        trial.gravity = scaled(cfg.gravity, c.acceleration)
        trial.frame = scaled(cfg.frame, c.acceleration)
        trial.forces_n = {n: scaled(f, c.member_forces) for n, f in cfg.forces_n.items()}
        trial.events = []
        for i, item in enumerate(cfg.events, 1):
            value = c.individual_events.get(i, c.events)
            if value:
                trial.events.append(item.model_copy(update=dict(
                    force_n=scaled(item.force_n, value), moment_nm=scaled(item.moment_nm, value))))
        return _loads(root, trial, x, t, bodies, cards, kit, apply_relief=False)

    # Apply relief after summation. Pure gravity alone can legitimately have no deformation.
    aero = 0.
    if cfg.flight:
        from .fitted_flight import combined
        aero, _ = combined(root, cfg, x, t, bodies, np.zeros_like(view["applied"]))
    if cfg.free_flight:
        K = tangent(x, t, bodies, *view["operators"])
    else:
        K, mask = system(view)
        inverse = factor(K[mask][:, mask])
    rows, envelope = [], {}
    for case in cases:
        progress("Solving "+case.name)
        if not cfg.flight and case.pressure not in (0., 1.):
            raise ValueError("Cannot scale a missing pressure field.")
        load, sources = mechanical(case)
        structural = wrench(x, load, cfg.origin_m)
        aerodynamic = wrench(x, case.pressure*aero, cfg.origin_m) if cfg.flight else None
        load += case.pressure*aero
        external = wrench(x, load, cfg.origin_m)
        if cfg.free_flight:
            load = relieve(cfg, kit, x, t, bodies, cards, load, sources)
        if not np.isfinite(load).all() or not np.any(load):
            raise ValueError(f"{case.name} has no finite nonzero load.")
        if cfg.free_flight:
            u = free_solve(K, load, x, t, bodies, cards)
            err = check_residual(K@u.ravel(), load.ravel(), slice(None))
            reaction = np.zeros_like(load)
        else:
            rhs = np.pad(load.ravel(), (0, len(mask)-load.size))
            z = expand(inverse(rhs[mask]), mask)
            internal = K@z
            err = check_residual(internal, rhs, mask)
            u = z[:load.size].reshape(x.shape)
            residual = internal-rhs
            residual[mask] = 0.
            reaction = residual[:load.size].reshape(x.shape)
        result = {}
        for b in bodies:
            name = b["name"]
            peak, cell = -1., None
            for i in range(b["first"], b["stop"], 12000):
                ix = t[i:min(i+12000, b["stop"])]
                vm = element_fields(x[ix], u[ix], cards[name])[-1]
                if vm.max() > peak:
                    peak = float(vm.max())
                    cell = int(i+vm.argmax())
            movement = float(np.linalg.norm(u[b["start"]:b["end"]], axis=1).max()*1000)
            result[name] = dict(stress_mpa=peak*1.e-6, motion_mm=movement, peak_cell=cell)
            limits = envelope.setdefault(name, {})
            for k in ("stress_mpa", "motion_mm"):
                if k not in limits or result[name][k] > limits[k]:
                    limits.update({k: result[name][k], k+"_case": case.name})
                    if k == "stress_mpa":
                        limits["peak_cell"] = cell
        closure = wrench(x, load+reaction, cfg.origin_m)
        scale = float(np.linalg.norm(load, axis=1).sum())
        span = float(np.linalg.norm(np.ptp(x-cfg.origin_m, axis=0)))
        if (np.linalg.norm(closure["force_n"]) > 1.e-5*scale or
                np.linalg.norm(closure["moment_nm"]) > 1.e-5*scale*span):
            raise ValueError(f"{case.name} failed six-component equilibrium.")
        rows.append(dict(name=case.name, residual=err, applied=wrench(x, load, cfg.origin_m),
                         external=external, mechanical=structural, pressure_load=aerodynamic,
                         balancing=sources.get("relief"), closure=closure,
                         reaction=wrench(x, reaction, cfg.origin_m), members=result))
    return dict(envelope=envelope, cases=rows, retained_pressure=bool(cfg.flight))
