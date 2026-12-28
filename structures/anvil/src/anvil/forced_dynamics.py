"""Bounded, initially resting, linear modal forced response in SI units."""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record
from .solids import SolidCase, applied_forces
from .solid_eigen import SolidEigenRequest


def default_forced_request():
    from importlib.resources import files

    return ForcedDynamicsRequest.model_validate_json(
        files("anvil").joinpath("data/forced-response.json").read_bytes()
    )


class ForcedDynamicsRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["forced_dynamics"] = "forced_dynamics"
    case: SolidCase
    density_kg_m3: FiniteFloat = Field(default=2700, gt=0, le=1e6)
    modes: StrictInt = Field(default=6, ge=1, le=20)
    damping_ratio: FiniteFloat = Field(default=0.02, ge=0, le=0.5)
    dt_s: FiniteFloat = Field(default=0.0002, ge=1e-9, le=10)
    load_factors: list[FiniteFloat] = Field(min_length=3, max_length=301)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @model_validator(mode="after")
    def valid(self):
        if any(s.pressure_pa for s in self.case.surface_loads):
            raise ValueError(
                "Forced response accepts nodal forces and dead surface resultants; pressure/follower loads are not qualified."
            )
        force = applied_forces(self.case)
        if not np.any(force) or max(abs(v) for v in self.load_factors) > 1e6:
            raise ValueError("Supply a nonzero force pattern and bounded load factors.")
        if len(self.case.mesh.tetrahedra) * (len(self.load_factors) - 1) > 60000:
            raise ValueError("Forced response is limited to 60,000 element-frames.")
        if self.dt_s * (len(self.load_factors) - 1) > 100:
            raise ValueError("Forced response duration is limited to 100 seconds.")
        for s in self.case.supports:
            if np.any(force[s.node, np.array(s.dofs) - 1]):
                raise ValueError("The force pattern must not load constrained DOFs.")
        self.eigen_request()
        return self

    @property
    def times(self):
        return np.arange(len(self.load_factors), dtype=float) * self.dt_s

    def eigen_request(self):
        c = self.case.model_copy(deep=True)
        c.forces, c.surface_loads = [], []
        return SolidEigenRequest(
            case=c,
            modes=self.modes,
            density_kg_m3=self.density_kg_m3,
            timeout_s=self.timeout_s,
        )


def oscillator_state(omega, damping, q, v, p0, slope, elapsed):
    """Exact underdamped oscillator with linear forcing, unit modal mass.

    This audit does not compute FE eigenpairs or replace the native response.
    """
    w = np.asarray(omega)
    decay, wd = damping * w, w * np.sqrt(1 - damping * damping)
    particular0 = p0 / w**2 - 2 * damping * slope / w**3
    vp = slope / w**2
    a = q - particular0
    b = (v - vp + decay * a) / wd
    co, si, ex = np.cos(wd * elapsed), np.sin(wd * elapsed), np.exp(-decay * elapsed)
    return (
        ex * (a * co + b * si) + particular0 + vp * elapsed,
        ex * ((b * wd - decay * a) * co + (-a * wd - decay * b) * si) + vp,
    )


def reference_history(omega, damping, modal_force, dt, factors):
    """Exact states plus independently quadrature-integrated work/dissipation."""
    w, p = np.asarray(omega), np.asarray(modal_force)
    q, v = np.zeros_like(w), np.zeros_like(w)
    work = loss = 0.0
    states = []
    slices = max(1, int(np.ceil(float(w.max()) * dt / np.pi)))
    if slices > 64:
        raise ValueError(
            "Time spacing is too coarse for the retained modal spectrum; reduce dt."
        )
    xi, weights = np.polynomial.legendre.leggauss(12)
    for first, last in zip(factors, factors[1:]):
        p0, slope = p * first, p * (last - first) / dt
        for a in range(slices):
            half, mid = dt / (2 * slices), (a + 0.5) * dt / slices
            for x, weight in zip(xi, weights):
                t = mid + half * x
                _, velocity = oscillator_state(w, damping, q, v, p0, slope, t)
                work += float((p0 + slope * t) @ velocity) * weight * half
                loss += float((2 * damping * w * velocity) @ velocity) * weight * half
        q, v = oscillator_state(w, damping, q, v, p0, slope, dt)
        states.append(dict(q=q.copy(), v=v.copy(), work=float(work), loss=float(loss)))
    return states
