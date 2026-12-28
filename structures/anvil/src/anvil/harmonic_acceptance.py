"""Native-basis/analytical reconstruction qualification, not native harmonic FEA."""
from pathlib import Path
import numpy as np
from .harmonic import HarmonicRequest, reconstruct_harmonic
from .eigen_archives import read_eigen_run
from .modal_participation import modal_matrix
from .solids import SolidForce


def qualify_harmonic_basis(eigen_directory):
    """Read-only qualification using F=M*phi_1 and an independent SDOF expression.

    The source must be a complete unloaded modal eigenarchive. No solver runs,
    source edits, stress qualification or frequency/modal convergence claims.
    """
    loaded = read_eigen_run(eigen_directory)
    er = loaded["request"]
    if er.analysis != "modal":
        raise ValueError("An unloaded modal eigenarchive is required.")
    mass, indices = modal_matrix(er, eigen_directory)
    mode = loaded["result"]["modes"][0]
    raw = np.asarray(mode["shape_unit_peak"]).ravel()
    phi = raw / np.sqrt(raw[indices] @ mass.dot(raw[indices]))
    force = np.zeros_like(raw)
    force[indices] = mass.dot(phi[indices])
    case = er.case.model_copy(deep=True)
    case.forces = [SolidForce(node=i, force_n=tuple(row))
                   for i, row in enumerate(force.reshape(-1, 3)) if np.any(row)]
    w = np.sqrt(mode["eigenvalue"])
    ratios = np.array([.01, 1., 100.])
    damping = .05
    request = HarmonicRequest(case=case, density_kg_m3=er.density_kg_m3,
                              modes=er.modes, timeout_s=er.timeout_s,
                              frequencies_hz=(w*ratios/(2*np.pi)).tolist(),
                              damping_ratio=damping)
    response = reconstruct_harmonic(request, eigen_directory)
    # Dimensionless independent SDOF form, unit modal forcing.
    expected = np.outer(1/(w*w) / (1-ratios*ratios + 2j*damping*ratios), phi)
    actual = response["displacement_m"].reshape(3, -1)
    errors = np.max(abs(actual-expected), axis=1) / np.max(abs(expected), axis=1)
    fixed = np.setdiff1d(np.arange(len(raw)), indices)
    fixed_zero = all(np.all(response[k].reshape(3, -1)[:, fixed] == 0)
                     for k in ("displacement_m", "velocity_m_s", "acceleration_m_s2"))
    limit = 3e-4  # Printed native shapes are not exactly orthogonal.
    passed = bool(np.isfinite(errors).all() and np.all(errors <= limit) and fixed_zero)
    return dict(kind="harmonic_basis_qualification", passed=passed,
                status="basis_reconstruction_checks_passed" if passed else "checks_failed",
                native_harmonic_executed=False,
                provenance="replay_checked_native_eigenbasis_plus_analytical_reconstruction",
                eigen_directory=str(Path(eigen_directory).resolve()),
                eigen_request_sha256=loaded["report"]["request_sha256"],
                executable_sha256=loaded["report"]["executable_sha256"],
                frequencies_hz=request.frequencies_hz, damping_ratio=damping,
                displacement_relative_errors=errors.tolist(), tolerance=limit,
                constrained_fields_exact_zero=fixed_zero)
