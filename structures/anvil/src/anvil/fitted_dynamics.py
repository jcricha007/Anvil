"""Modal response about an installed equilibrium under a proportional excitation."""
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from scipy.linalg import expm

from . import fitted_modes
from .fitted_mechanics import expand, factor
from .models import Record


class Dynamic(Record):
    count: int = Field(ge=1, le=12, strict=True)
    damping_ratio: FiniteFloat = Field(ge=0., lt=1.)
    prestress_factor: FiniteFloat = Field(ge=-1.e4, le=1.e4)
    modal_damping: list[FiniteFloat] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def ratios(self):
        if self.modal_damping and (len(self.modal_damping) != self.count or
                                   any(not 0. <= d < 1. for d in self.modal_damping)):
            raise ValueError("Provide one damping ratio in [0,1) per retained mode.")
        return self

    def damping(self):
        return np.asarray(self.modal_damping or [self.damping_ratio]*self.count)


class Spectrum(Dynamic):
    excitation: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(min_length=1, max_length=256)


class Pulse(Dynamic):
    step_s: FiniteFloat = Field(gt=0.)
    multipliers: list[FiniteFloat] = Field(min_length=2, max_length=2048)


def basis(view, cfg, progress):
    vectors, coefficients, reference = [], [], []

    def collect(xyz, mass, eigenvalue):
        vectors.append(xyz.ravel().copy())
        coefficients.append(float((xyz*view["applied"]).sum())/(mass*eigenvalue))

    def tangent(K, mask):
        force = np.pad(view["applied"].ravel(), (0, len(mask)-view["x"].size))
        z = expand(factor(K[mask][:, mask])(force[mask]), mask)
        reference.append(float(z@force))

    modes = fitted_modes.run(view, dict(count=cfg.count), progress, collect=collect,
                             prestress=cfg.prestress_factor, tangent=tangent)
    if len(vectors) != cfg.count or not reference[0] > 0.:
        raise ValueError("Require the requested positive modes and a nonzero free load.")
    columns = np.array(vectors).T*np.asarray(coefficients)
    compliance = float(view["applied"].ravel()@columns.sum(axis=1)/reference[0])
    if not np.isfinite(compliance) or not -1.e-8 <= compliance <= 1.00001:
        raise ValueError("Modal projection is inconsistent with the loaded tangent.")
    hz = np.array([v["frequency_hz"] for v in modes["modes"]])
    warnings = []
    if compliance < .95:
        warnings.append("Less than 95% of tangent compliance recovered. Increase the mode count.")
    details = dict(prestress_factor=cfg.prestress_factor, modal=modes, warnings=warnings,
                   tangent_compliance_j=reference[0], static_compliance_fraction=compliance)
    return columns, hz, details


def summarize(field, bodies):
    xyz = field.reshape(-1, 3)
    peak = np.sqrt((np.sum(abs(xyz)**2, axis=1)+abs(np.sum(xyz**2, axis=1)))/2)*1000
    if not np.isfinite(peak).all():
        raise ValueError("Nonfinite response. Review the forcing history and time scale.")
    i = int(peak.argmax())
    axis = int(np.abs(xyz[i]).argmax())
    row = dict(peak_mm=float(peak[i]), peak_node=i, axis="XYZ"[axis],
               members_mm={b["name"]: float(peak[b["start"]:b["end"]].max()) for b in bodies})
    if np.iscomplexobj(xyz):
        row["phase_deg"] = float(np.angle(xyz[i, axis], deg=True)) if peak[i] else None
    else:
        row["signed_xyz_mm"] = (xyz[i]*1000.).tolist()
    return row


def sweep(view, settings, progress):
    cfg = Spectrum.model_validate(settings)
    hz, scale, phase = np.array(cfg.excitation).T
    if hz[0] < 0 or hz[-1] > 1.e8 or np.any(np.diff(hz) <= 0) or np.any(scale < 0) or not scale.any():
        raise ValueError("Use increasing nonnegative frequencies and nonnegative amplitudes with some excitation.")
    if np.any(cfg.damping() <= 0.):
        raise ValueError("Select positive damping for a harmonic sweep.")
    columns, modes, result = basis(view, cfg, progress)
    if hz[-1] >= modes[-1]:
        result["warnings"].append("The sweep reaches the last retained mode. Check truncation.")
    samples = []
    for f, a, phi in cfg.excitation:
        progress("Computing loaded frequency response")
        r = f/modes
        q = a*np.exp(1j*np.deg2rad(phi))/(1.-r**2+2j*cfg.damping()*r)
        row = summarize(columns@q, view["preview"]["data"]["bodies"])
        samples.append(dict(hz=f, scale=a, input_phase_deg=phi, **row))
    return dict(**result, damping_by_mode=cfg.damping().tolist(), samples=samples, largest_sample=max(samples, key=lambda s: s["peak_mm"]))


def history(hz, damping, step, loads):
    """Exact modal increments for a piecewise-linear multiplier, at uniform samples."""
    omega = 2*np.pi*np.asarray(hz)
    # State is displacement per unit static response, its rate, multiplier and slope.
    if step*omega.max() > 1.e4:
        raise ValueError("Time step is too large for the retained frequencies.")
    advance = np.array([expm(step*np.array([[0., 1., 0., 0.],
        [-w*w, -2*zeta*w, w*w, 0.], [0., 0., 0., 1.], [0., 0., 0., 0.]])) for w, zeta in zip(omega, np.broadcast_to(damping, omega.shape))])
    state = np.zeros((len(omega), 4))
    yield state[:, 0].copy()
    for start, end in zip(loads, loads[1:]):
        state[:, 2] = start
        state[:, 3] = (end-start)/step
        state = np.einsum("ijk,ik->ij", advance, state)
        yield state[:, 0].copy()


def pulse(view, settings, progress):
    cfg = Pulse.model_validate(settings)
    if not any(cfg.multipliers):
        raise ValueError("Provide a nonzero force history.")
    columns, modes, result = basis(view, cfg, progress)
    if modes[-1]*cfg.step_s > .05:
        result["warnings"].append("Fewer than 20 samples per highest modal cycle. Refine the time grid.")
    rows = []
    for i, q in enumerate(history(modes, cfg.damping(), cfg.step_s, cfg.multipliers)):
        if i % 16 == 0:
            progress("Recovering transient member motion")
        row = summarize(columns@q, view["preview"]["data"]["bodies"])
        rows.append(dict(time_s=i*cfg.step_s, scale=cfg.multipliers[i], **row))
    return dict(**result, damping_by_mode=cfg.damping().tolist(), samples=rows, largest_sample=max(rows, key=lambda s: s["peak_mm"]))
