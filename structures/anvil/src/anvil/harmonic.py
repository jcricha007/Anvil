"""Bounded harmonic modal reconstruction; NOT a native harmonic solve.

Peak phasor convention: f(t) = Re(F exp(+i Omega t)). Modes are real columns.
The general kernel audits its supplied basis, but does not establish provenance.
Use reconstruct_harmonic for a replay-checked native eigenarchive.
"""
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .models import Record
from .solids import SolidCase, applied_forces
from .solid_eigen import SolidEigenRequest

MAX_FREQUENCIES = 301
MAX_COMPONENT_SAMPLES = 2_000_000
BASIS_TOLERANCE = 2e-4
BACKWARD_TOLERANCE = 2e-6


def _real(value, name):
    if np.iscomplexobj(value):
        raise ValueError(f"{name} must be real.")
    a = np.asarray(value, dtype=float)
    if not np.isfinite(a).all():
        raise ValueError(f"{name} must be finite.")
    return a


def _frequencies(value):
    f = _real(value, "Frequencies")
    if (f.ndim != 1 or not 1 <= len(f) <= MAX_FREQUENCIES
            or np.any(f <= 0) or np.any(f > 1e9) or np.any(np.diff(f) <= 0)):
        raise ValueError("Supply 1-301 strictly increasing positive frequencies <= 1e9 Hz.")
    return f


class HarmonicRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["harmonic_reconstruction"] = "harmonic_reconstruction"
    case: SolidCase
    density_kg_m3: FiniteFloat = Field(gt=0, le=1e6)
    modes: StrictInt = Field(default=6, ge=1, le=20)
    damping_ratio: FiniteFloat = Field(default=0.02, gt=0, le=0.5)
    frequencies_hz: list[FiniteFloat] = Field(min_length=1, max_length=MAX_FREQUENCIES)
    load_factor: FiniteFloat = Field(default=1, ge=-1e6, le=1e6)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @model_validator(mode="after")
    def supported(self):
        _frequencies(self.frequencies_hz)
        if len(self.frequencies_hz) * len(self.case.mesh.nodes) * 3 > MAX_COMPONENT_SAMPLES:
            raise ValueError("Harmonic response exceeds its component-frequency budget.")
        if any(s.pressure_pa for s in self.case.surface_loads):
            raise ValueError("Pressure/follower loads are not qualified.")
        force = applied_forces(self.case)
        if not np.any(force):
            raise ValueError("Supply a nonzero spatial force pattern.")
        for support in self.case.supports:
            if np.any(force[support.node, np.array(support.dofs) - 1]):
                raise ValueError("The force pattern must not load constrained DOFs.")
        self.eigen_request()
        return self

    def eigen_request(self):
        case = self.case.model_copy(deep=True)
        case.forces, case.surface_loads = [], []
        return SolidEigenRequest(case=case, density_kg_m3=self.density_kg_m3,
                                 modes=self.modes, timeout_s=self.timeout_s)


def _product(matrix, columns, name):
    from .eigen_results import UpperMatrix
    n = columns.shape[0]
    if isinstance(matrix, UpperMatrix):
        if matrix.n != n:
            raise ValueError(f"{name} dimension differs from the basis.")
        product = np.column_stack([matrix.dot(v) for v in columns.T])
    else:
        matrix = _real(matrix, name)
        if matrix.shape != (n, n) or not np.allclose(matrix, matrix.T, rtol=0, atol=1e-12 * max(np.max(abs(matrix)), 1e-300)):
            raise ValueError(f"{name} must be a symmetric square matrix matching the basis.")
        try:
            np.linalg.cholesky(matrix)
        except np.linalg.LinAlgError as exc:
            raise ValueError(f"{name} must be positive definite.") from exc
        product = matrix @ columns
    return _real(product, name + " action")


def modal_harmonic_response(omega_rad_s, shapes, mass, stiffness, force, frequencies_hz, damping_ratio):
    """Return complex displacement/velocity/acceleration arrays [frequency, DOF].

    Real shapes need not be mass-normalized. The supplied matrices and eigenpairs
    must agree; this is a reduced-model audit, not proof of FE/model accuracy.
    Matrix inputs are dense arrays or the validated native UpperMatrix format.
    """
    w, x, f = (_real(omega_rad_s, "Modal frequencies"),
               _real(shapes, "Shapes"), _real(force, "Force"))
    hz = _frequencies(frequencies_hz)
    z = _real(damping_ratio, "Damping")
    if z.ndim != 0 or not 0 < z <= 0.5:
        raise ValueError("Damping ratio must be positive and <= 0.5.")
    if (w.ndim != 1 or not 1 <= len(w) <= 20 or np.any(w <= 0)
            or np.any(w > 1e12) or np.any(np.diff(w) < 0)
            or x.ndim != 2 or x.shape[1] != len(w) or x.shape[0] < len(w)
            or f.shape != (x.shape[0],)):
        raise ValueError("Invalid modal spectrum, basis or force dimensions.")
    if x.shape[0] * len(hz) > MAX_COMPONENT_SAMPLES:
        raise ValueError("Harmonic response exceeds its component-frequency budget.")
    mx, kx = _product(mass, x, "Mass"), _product(stiffness, x, "Stiffness")
    gm = np.sum(x * mx, axis=0)
    if not np.isfinite(gm).all() or np.any(gm <= 0):
        raise ValueError("Modes require positive finite generalized masses.")
    scale = np.sqrt(gm)
    phi, mphi, kphi = x / scale, mx / scale, kx / scale
    gram = phi.T @ mphi
    residual = kphi - mphi * w**2
    # Match the native eigen audit: rounded bending vectors can have large
    # action-relative residuals after cancellation. Use matrix-norm backward
    # error AND the Rayleigh identity, never a relaxed response tolerance.
    def matrix_norm(matrix):
        from .eigen_results import UpperMatrix
        return matrix.norm if isinstance(matrix, UpperMatrix) else np.linalg.norm(matrix, ord=np.inf)
    denominator = (matrix_norm(stiffness) + w**2 * matrix_norm(mass)) * np.max(abs(phi), axis=0)
    rayleigh_error = abs(np.sum(phi * kphi, axis=0) / w**2 - 1)
    if (not np.isfinite(gram).all() or np.max(abs(gram - np.eye(len(w)))) > BASIS_TOLERANCE
            or not np.isfinite(denominator).all() or np.any(denominator <= 0)
            or not np.isfinite(rayleigh_error).all()
            or not np.isfinite(residual).all()
            or np.any(rayleigh_error > BASIS_TOLERANCE)
            or np.any(np.max(abs(residual), axis=0) / denominator > BACKWARD_TOLERANCE)):
        raise ValueError("Basis fails mass orthogonality or eigenpair residual checks.")
    om = 2 * np.pi * hz[:, None]
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        q = (phi.T @ f)[None, :] / (w**2 - om**2 + 2j * float(z) * w * om)
        u = q @ phi.T
        v, a = 1j * om * u, -om**2 * u
    if not all(np.isfinite(value).all() for value in (q, u, v, a)):
        raise ValueError("Nonfinite harmonic reconstruction.")
    return dict(frequencies_hz=hz, displacement_m=u, velocity_m_s=v,
                acceleration_m_s2=a, modal_coordinates=q,
                provenance="supplied_basis_modal_reconstruction", native_harmonic_executed=False)


def component_fields(phasor):
    """Component peak amplitudes and radians; exact-zero components have no phase."""
    value = np.asarray(phasor, dtype=complex)
    if not np.isfinite(value).all():
        raise ValueError("Phasors must be finite.")
    with np.errstate(over="ignore", invalid="ignore"):
        amplitude = abs(value)
    if not np.isfinite(amplitude).all():
        raise ValueError("Component amplitudes must be finite.")
    phase = np.angle(value).astype(object)
    phase = np.where(amplitude == 0, None, phase)
    return dict(real=value.real.tolist(), imaginary=value.imag.tolist(),
                amplitude=amplitude.tolist(), phase_rad=phase.tolist())


def physical_field(phasor, phase_rad):
    """Physical components at a common forcing phase, not a vector cycle peak."""
    phase = _real(phase_rad, "Phase")
    value = np.asarray(phasor, dtype=complex)
    if phase.ndim or not np.isfinite(value).all():
        raise ValueError("Supply finite phasors and one finite phase.")
    with np.errstate(over="ignore", invalid="ignore"):
        field = (value * np.exp(1j * float(phase))).real
    if not np.isfinite(field).all():
        raise ValueError("Phase-selected physical fields must be finite.")
    return field


def reconstruct_harmonic(request, eigen_directory):
    """Replay an exact matching native unloaded eigenarchive, then reconstruct.

    Returns in-memory arrays, with exact zeros at fixed DOFs. Does not launch a
    harmonic solver, save a harmonic archive, reconstruct stress or qualify peaks.
    """
    from .eigen_archives import read_eigen_run
    from .modal_participation import modal_matrix
    from .eigen_results import UpperMatrix
    from .io import case_digest
    r = HarmonicRequest.model_validate(request.model_dump() if isinstance(request, HarmonicRequest) else request)
    loaded = read_eigen_run(eigen_directory)
    if case_digest(loaded["request"]) != case_digest(r.eigen_request()):
        raise ValueError("Harmonic request does not match the checked unloaded eigenarchive.")
    mass, indices = modal_matrix(r.eigen_request(), eigen_directory)
    stiffness = UpperMatrix(Path(eigen_directory) / "matrices/model.sti", len(indices))
    modes = loaded["result"]["modes"]
    shapes = np.array([m["shape_unit_peak"] for m in modes]).reshape(r.modes, -1).T
    response = modal_harmonic_response(
        np.sqrt([m["eigenvalue"] for m in modes]), shapes[indices], mass, stiffness,
        applied_forces(r.case).ravel()[indices] * r.load_factor,
        r.frequencies_hz, r.damping_ratio)
    for key in ("displacement_m", "velocity_m_s", "acceleration_m_s2"):
        full = np.zeros((len(r.frequencies_hz), shapes.shape[0]), dtype=complex)
        full[:, indices] = response[key]
        response[key] = full.reshape(len(r.frequencies_hz), -1, 3)
    response.update(provenance="replay_checked_native_eigenbasis_modal_reconstruction",
                    request_sha256=case_digest(r),
                    eigen_request_sha256=loaded["report"]["request_sha256"],
                    executable_sha256=loaded["report"]["executable_sha256"])
    return response
