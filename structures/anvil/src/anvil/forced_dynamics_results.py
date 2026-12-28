"""Audit native transient fields using checked modes and exact oscillator states."""

import re
from pathlib import Path
import numpy as np
from .models import SolveError
from .eigen_results import _rows, eigen_result, check_frd, UpperMatrix
from .modal_participation import modal_matrix, matrix_columns, modal_participation
from .solids import (
    applied_forces,
    GAUSS,
    gradients,
    strain_vector,
    elasticity,
    stress_invariants,
)
from .forced_dynamics import reference_history
from .mystran_native import _text
from .io import case_digest

RESPONSE_TOLERANCE = 3e-4  # Native DAT mode/state fields have seven significant digits.
STRESS_TOLERANCE = 2e-4
ENERGY_TOLERANCE = 5e-4


def dat_rounding_bound(values):
    """Half a printed last digit for CalculiX's seven-significant-digit vectors.

    Different component magnitudes have different absolute rounding intervals.
    Zero is kept exact, as in the native constrained/zero-response tables.
    """
    a = np.abs(np.asarray(values, dtype=float))
    return np.where(
        a > 0, 0.5 * 10.0 ** (np.floor(np.log10(np.maximum(a, 1e-300))) - 6), 0.0
    )


def read_dynamic_fields(request, directory):
    lines = _text(Path(directory) / "dynamic/model.dat").splitlines()
    headers = {
        "displacements (vx,vy,vz) for set ALLN and time": "displacement_m",
        "velocities (vx,vy,vz) for set ALLN and time": "velocity_m_s",
        "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set ALLE and time": "ip_stress_pa",
    }
    expected_order = list(headers.values())
    rows, increment, step, seen = [], None, None, []
    nn, ne = len(request.case.mesh.nodes), len(request.case.mesh.tetrahedra)
    for i, raw in enumerate(lines):
        compact = re.sub(r"\s+", "", raw)
        if re.fullmatch(r"STEP\d+", compact):
            step = int(compact[4:])
        if re.fullmatch(r"INCREMENT\d+", compact):
            increment = int(compact[9:])
        for header, key in headers.items():
            if not raw.strip().startswith(header):
                continue
            number = len(seen) // 3 + 1
            if (
                step != 1
                or increment != number
                or number >= len(request.load_factors)
                or key != expected_order[len(seen) % 3]
            ):
                raise SolveError("Dynamic DAT step/increment/field order mismatch.")
            try:
                time = float(raw.strip()[len(header) :])
            except ValueError as exc:
                raise SolveError("Invalid native dynamic timestamp.") from exc
            target = request.times[number]
            if not np.isfinite(time) or abs(time - target) > 6e-7 * target:
                raise SolveError("Dynamic DAT timestamp differs from the request.")
            if key == "displacement_m":
                rows.append(dict(step=number, time_s=float(target)))
            a = _rows(lines, i + 1)
            if key == "ip_stress_pa":
                if a.shape != (4 * ne, 8) or not np.array_equal(
                    a[:, :2],
                    np.column_stack(
                        [
                            np.repeat(np.arange(1, ne + 1), 4),
                            np.tile(np.arange(1, 5), ne),
                        ]
                    ),
                ):
                    raise SolveError(
                        "Missing, duplicated or reordered native integration-point stresses."
                    )
                value = a[:, [2, 3, 4, 5, 7, 6]].reshape(ne, 4, 6)
            else:
                if a.shape != (nn, 4) or not np.array_equal(
                    a[:, 0], np.arange(1, nn + 1)
                ):
                    raise SolveError(
                        "Missing, duplicated or reordered native nodal vectors."
                    )
                value = a[:, 1:]
            rows[-1][key] = value
            seen.append(key)
    if seen != expected_order * (len(request.load_factors) - 1):
        raise SolveError("Incomplete or extra native dynamic frames.")
    check_frd(
        request.eigen_request(),
        Path(directory) / "dynamic/model.frd",
        [f[k] for f in rows for k in ("displacement_m", "velocity_m_s")],
        None,
        field_names=["DISP", "VELO"] * len(rows),
        times=[f["time_s"] for f in rows for _ in (0, 1)],
    )
    return rows


def forced_result(request, directory):
    root = Path(directory)
    er = request.eigen_request()
    basis = eigen_result(er, root)
    if not basis["passed"]:
        raise SolveError("Forced response requires checked native eigenpairs.")
    participation = modal_participation(er, basis, root)
    mass, indices = modal_matrix(er, root)
    stiffness = UpperMatrix(root / "matrices/model.sti", len(indices))
    raw_shapes = (
        np.array([m["shape_unit_peak"] for m in basis["modes"]])
        .reshape(request.modes, -1)
        .T
    )
    vectors = raw_shapes[indices]
    generalized = np.sum(vectors * matrix_columns(mass, vectors), axis=0)
    phi = vectors / np.sqrt(generalized)
    full_phi = raw_shapes / np.sqrt(generalized)
    omega = np.sqrt([m["eigenvalue"] for m in basis["modes"]])
    force = applied_forces(request.case).ravel()[indices]
    modal_force = phi.T @ force
    reference = reference_history(
        omega, request.damping_ratio, modal_force, request.dt_s, request.load_factors
    )
    native = read_dynamic_fields(request, root)
    expected_u = np.array([full_phi @ s["q"] for s in reference])
    expected_v = np.array([full_phi @ s["v"] for s in reference])
    u_scale = max(float(np.max(abs(expected_u))), 1e-15)
    v_scale = max(float(np.max(abs(expected_v))), 1e-15)
    ref_energy = np.array(
        [
            0.5 * (s["v"] @ s["v"] + (omega * s["q"]) @ (omega * s["q"]))
            for s in reference
        ]
    )
    energy_scale = max(
        float(max(ref_energy)), max(abs(s["work"]) for s in reference), 1e-24
    )
    x, t = np.asarray(request.case.mesh.nodes), np.asarray(request.case.mesh.tetrahedra)
    c = elasticity(request.case.material)
    gradients_cache = [[gradients(x[row], l)[1] for l in GAUSS] for row in t]
    stress_scale = max(
        max(float(np.max(abs(f["ip_stress_pa"]))) for f in native), 1e-12
    )
    frames, fixed = [], np.setdiff1d(np.arange(x.size), indices)
    limits = dict(
        displacement_relative=RESPONSE_TOLERANCE,
        velocity_relative=RESPONSE_TOLERANCE,
        stress_relative=STRESS_TOLERANCE,
        energy_relative=ENERGY_TOLERANCE,
        fixed_displacement_relative=1e-10,
        fixed_velocity_relative=1e-10,
        reference_work_balance_relative=1e-8,
    )
    for i, (f, ref) in enumerate(zip(native, reference)):
        u, v = f["displacement_m"].ravel(), f["velocity_m_s"].ravel()
        uf, vf = u[indices], v[indices]
        kinetic, strain = (
            float(0.5 * vf @ mass.dot(vf)),
            float(0.5 * uf @ stiffness.dot(uf)),
        )
        recovered = np.array(
            [
                [
                    c @ strain_vector(f["displacement_m"][row], g)
                    for g in gradients_cache[e]
                ]
                for e, row in enumerate(t)
            ]
        )
        # Differentiation magnifies DAT displacement rounding, especially when
        # bending strains subtract much larger rotations. Propagate each printed
        # component's half-last-digit interval through B and C; do not enlarge
        # the physical tolerance or use a blanket stress absolute floor.
        u_round = dat_rounding_bound(f["displacement_m"])
        stress_round = np.array(
            [
                [
                    abs(c) @ strain_vector(u_round[row], abs(g))
                    for g in gradients_cache[e]
                ]
                for e, row in enumerate(t)
            ]
        )
        stress_round += dat_rounding_bound(f["ip_stress_pa"])
        stress_difference = abs(recovered - f["ip_stress_pa"])
        checks = dict(
            displacement_relative=float(np.max(abs(u - expected_u[i])) / u_scale),
            velocity_relative=float(np.max(abs(v - expected_v[i])) / v_scale),
            stress_relative=float(
                np.max(np.maximum(stress_difference - stress_round, 0))
            )
            / stress_scale,
            energy_relative=abs(kinetic + strain + ref["loss"] - ref["work"])
            / energy_scale,
            fixed_displacement_relative=float(np.max(abs(u[fixed])) / u_scale),
            fixed_velocity_relative=float(np.max(abs(v[fixed])) / v_scale),
            reference_work_balance_relative=abs(
                ref_energy[i] + ref["loss"] - ref["work"]
            )
            / energy_scale,
        )
        vm, _ = stress_invariants(f["ip_stress_pa"])
        frames.append(
            dict(
                step=f["step"],
                time_s=f["time_s"],
                load_factor=request.load_factors[i + 1],
                displacement_m=f["displacement_m"].tolist(),
                velocity_m_s=f["velocity_m_s"].tolist(),
                ip_stress_pa=f["ip_stress_pa"].tolist(),
                ip_von_mises_pa=vm.tolist(),
                kinetic_energy_j=kinetic,
                strain_energy_j=strain,
                maximum_stress_difference_pa=float(np.max(stress_difference)),
                maximum_stress_print_rounding_bound_pa=float(np.max(stress_round)),
                reference_external_work_j=ref["work"],
                reference_damping_loss_j=ref["loss"],
                checks=checks,
                passed=all(checks[k] <= v for k, v in limits.items()),
            )
        )
    return dict(
        schema_version="1.0",
        kind="forced_dynamics_result",
        request_sha256=case_digest(request),
        passed=all(f["passed"] for f in frames),
        frames=frames,
        check_limits=limits,
        modes=request.modes,
        frequencies_hz=[m["frequency_hz"] for m in basis["modes"]],
        basis_checks=basis["checks"],
        mass_kg=basis["mass_kg"],
        captured_free_translation_mass_fraction=participation["modes"][-1][
            "cumulative_mass_fraction"
        ],
        samples_per_highest_mode_period=float(2 * np.pi / (omega[-1] * request.dt_s)),
        warnings=[
            "Linear initially resting modal response; modal truncation requires a separate mode-count study.",
            "Energy/work checks apply to the retained modal model; damping loss and work are independently integrated reference quantities.",
            "Stored values are physical-time samples, not guaranteed between-sample peaks. Refine the load/sample history when needed.",
            "No base motion, contact, plasticity, prestress, follower pressure or finite-deformation dynamics.",
        ],
    )
