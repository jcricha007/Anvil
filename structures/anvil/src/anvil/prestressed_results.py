"""Independent elastic-state, tangent-action and native prestressed mode audits."""

import re
import numpy as np
from .models import CaseError, SolveError
from .solids import GAUSS, gradients
from .nonlinear_results import nonlinear_result
from .eigen_results import read_dat_lines, check_frd, audit_eigenpairs, UpperMatrix
from .modal_participation import modal_matrix, matrix_columns
from .mystran_native import _text
from .prestressed_modal import (
    PRELOAD_MATCH_TOLERANCE,
    ELASTIC_CHECK_TOLERANCE,
    MAX_PRELOAD_STRAIN,
    MIN_TANGENT_PIVOT,
    MAX_PRESTRESSED_DOFS,
)


def elastic_quadrature(request, frame):
    x = np.asarray(request.case.mesh.nodes)
    u = np.asarray(frame["displacement_m"])
    e, nu = request.case.material.young_modulus_pa, request.case.material.poisson_ratio
    mu, lam = e / (2 * (1 + nu)), e * nu / ((1 + nu) * (1 - 2 * nu))
    points, predicted, strain = [], [], 0.0
    for row in np.asarray(request.case.mesh.tetrahedra):
        for q in GAUSS:
            _, g, jac = gradients(x[row], q)
            f = np.eye(3) + u[row].T @ g
            j = float(np.linalg.det(f))
            if not np.isfinite(j) or j <= 0:
                raise SolveError("Preload contains an inverted deformation.")
            green = (f.T @ f - np.eye(3)) / 2
            strain = max(strain, float(np.max(np.abs(np.linalg.eigvalsh(green)))))
            second_piola = lam * np.trace(green) * np.eye(3) + 2 * mu * green
            sigma = f @ second_piola @ f.T / j
            predicted.append(sigma[[0, 1, 2, 0, 1, 2], [0, 1, 2, 1, 2, 0]])
            points.append((row, g, jac / 24, f, second_piola, lam, mu))
    native = np.asarray(frame["ip_stress_pa"]).reshape(-1, 6)
    scale = max(float(np.max(np.abs(native))), e * 1e-9)
    error = float(np.max(np.abs(np.array(predicted) - native))) / scale
    return points, dict(constitutive_stress_relative=error, maximum_green_strain=strain)


def check_preload_elasticity(request, frame):
    _, checks = elastic_quadrature(request, frame)
    if checks["constitutive_stress_relative"] > ELASTIC_CHECK_TOLERANCE:
        raise SolveError(
            "Preload stresses do not reproduce the elastic finite-strain constitutive law."
        )
    if checks["maximum_green_strain"] > MAX_PRELOAD_STRAIN:
        raise SolveError(
            "Preload exceeds the qualified 1% principal Green-strain envelope."
        )
    return checks


def tangent_actions(request, frame, vectors):
    """Differentiate integrated P = F S in supplied directions; never solve FE equations."""
    points, _ = elastic_quadrature(request, frame)
    vectors = np.asarray(vectors)
    action = np.zeros_like(vectors)
    for row, g, weight, f, s, lam, mu in points:
        for col in range(vectors.shape[2]):
            df = vectors[row, :, col].T @ g
            dg = (df.T @ f + f.T @ df) / 2
            ds = lam * np.trace(dg) * np.eye(3) + 2 * mu * dg
            dp = df @ s + f @ ds
            np.add.at(action[:, :, col], row, weight * (g @ dp.T))
    return action


def positive_tangent(matrix):
    """Bounded Cholesky audit of the entire diagonally scaled native tangent."""
    from scipy.linalg import cholesky, LinAlgError

    if matrix.n > MAX_PRESTRESSED_DOFS:
        raise CaseError("Native tangent exceeds the bounded audit size.")
    a = np.zeros((matrix.n, matrix.n), order="F")
    a[matrix.i, matrix.j] = matrix.v
    a[matrix.j, matrix.i] = matrix.v
    diagonal = a.diagonal().copy()
    if np.any(diagonal <= 0):
        raise SolveError(
            "Preloaded tangent is not positive definite; stable modes are not qualified."
        )
    scale = np.sqrt(diagonal)
    a /= scale[:, None]
    a /= scale[None, :]
    try:
        factor = cholesky(a, lower=True, overwrite_a=True, check_finite=False)
    except LinAlgError as exc:
        raise SolveError(
            "Preloaded tangent is not positive definite; unstable or singular state refused."
        ) from exc
    pivot = float(np.min(factor.diagonal() ** 2))
    if pivot <= MIN_TANGENT_PIVOT:
        raise SolveError(
            "Preloaded tangent is too close to singular for this qualification."
        )
    return pivot


def state_difference(request, reference, current):
    size = float(np.ptp(request.case.mesh.nodes, axis=0).max())
    floors = dict(
        displacement_m=size * 1e-9,
        ip_stress_pa=request.case.material.young_modulus_pa * 1e-9,
        reaction_n=request.case.material.young_modulus_pa * size**2 * 1e-12,
    )
    errors = {}
    for key, floor in floors.items():
        a, b = np.asarray(reference[key]), np.asarray(current[key])
        scale = max(float(np.abs(a).max()), float(np.abs(b).max()), floor)
        errors[key] = float(np.abs(a - b).max()) / scale
    if max(errors.values()) > PRELOAD_MATCH_TOLERANCE:
        raise SolveError(
            "Modal/matrix stage does not reproduce the checked preload state."
        )
    return errors


def prestressed_result(request, root, source):
    reference = source["result"]["frames"][-1]
    elastic = check_preload_elasticity(request, reference)
    native_lines = _text(root / "native/model.dat").splitlines()
    positions = [
        i
        for i, line in enumerate(native_lines)
        if re.sub(r"\s+", "", line) == "EIGENVALUEOUTPUT"
    ]
    if len(positions) != 1:
        raise SolveError(
            "Expected one prestressed frequency step after the static preload."
        )
    split = positions[0]
    static = nonlinear_result(
        request.preload, root / "native", dat_text="\n".join(native_lines[:split])
    )
    matrix_static = nonlinear_result(request.preload, root / "matrices")
    if not static["passed"] or not matrix_static["passed"]:
        raise SolveError("Repeated preload failed independent equilibrium checks.")
    matches = {}
    for stage, replay in (("native", static), ("matrices", matrix_static)):
        matches[stage] = state_difference(request, reference, replay["frames"][-1])
        check_preload_elasticity(request, replay["frames"][-1])
    table, shapes, _ = read_dat_lines(request, native_lines[split:])
    check_frd(
        request,
        root / "native/model.frd",
        shapes,
        None,
        prefix_vectors=[np.asarray(f["displacement_m"]) for f in static["frames"]],
    )
    _, indices = modal_matrix(request, root)
    stiffness = UpperMatrix(root / "matrices/model.sti", len(indices))
    pivot = positive_tangent(stiffness)
    result = audit_eigenpairs(request, root, table, shapes)
    if not result["passed"]:
        raise SolveError(
            "Prestressed eigenpairs failed native matrix consistency checks."
        )
    vectors = np.stack([m["shape_unit_peak"] for m in result["modes"]], axis=2)
    action = tangent_actions(request, reference, vectors).reshape(-1, request.modes)[
        indices
    ]
    free = vectors.reshape(-1, request.modes)[indices]
    native_action = matrix_columns(stiffness, free)
    relative = float(
        np.max(
            np.abs(np.sum(free * (action - native_action), axis=0))
            / np.abs(np.sum(free * native_action, axis=0))
        )
    )
    backward = float(
        np.max(
            np.max(np.abs(action - native_action), axis=0)
            / (stiffness.norm * np.max(np.abs(free), axis=0))
        )
    )
    if relative > ELASTIC_CHECK_TOLERANCE or backward > 2e-6:
        raise SolveError(
            "Native preloaded tangent does not reproduce independent elastic tangent actions."
        )
    result.update(
        kind="prestressed_modal_result",
        reference_state="checked elastic nonlinear equilibrium",
        preload_displacement_m=reference["displacement_m"],
        preload_checks=elastic,
        state_matches=matches,
        tangent_checks=dict(
            minimum_scaled_cholesky_pivot=pivot,
            modal_energy_relative=relative,
            action_backward_error=backward,
        ),
        repeated_preload_checks={
            "native": static["checks"],
            "matrices": matrix_static["checks"],
        },
    )
    result["warnings"] = [
        "Small undamped perturbations about the checked elastic equilibrium; dead forces and unchanged homogeneous supports only.",
        "Preload deformation is physical; displayed modal amplitude and animation speed are visual choices.",
        "Stable native tangent is checked by bounded Cholesky; this is not a nonlinear buckling/collapse prediction.",
        "Elastic principal Green strain is limited to 1%; no plasticity, contact, follower pressure, thermal preload or rotation.",
        "Normalized shapes have arbitrary sign and amplitude; mass capture and matrix checks do not establish mesh accuracy.",
    ]
    return result
