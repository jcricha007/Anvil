"""Independent C3D10 kinematics, constitutive, equilibrium and energy checks."""

import numpy as np
from .solids import (
    GAUSS,
    gradients,
    strain_vector,
    elasticity,
    stress_invariants,
    applied_forces,
)
from .models import SolveError
from .io import case_digest


def solid_result(case, raw, *, element_materials=None, prescribed=None,
                 stiffness_pa=None, checkpoint=lambda: None):
    from .calculix import CHECK_TOLERANCE

    checkpoint()
    x = np.asarray(case.mesh.nodes)
    t = np.asarray(case.mesh.tetrahedra)
    n = len(x)
    ne = len(t)
    specs = {
        "displacement_m": (n, 3),
        "native_force_n": (n, 3),
        "nodal_stress_pa": (n, 6),
        "ip_stress_pa": (ne, 4, 6),
        "ip_strain_tensor": (ne, 4, 6),
        "ip_energy_density_j_m3": (ne, 4),
    }
    values = {}
    for key, shape in specs.items():
        v = np.asarray(raw.get(key), float)
        if v.shape != shape or not np.isfinite(v).all():
            raise SolveError("Invalid native solid field: " + key)
        values[key] = v
    u = values["displacement_m"]
    interval_check = case.mesh.provenance.get('displacement_verification') == 'calculix-dat-rounding-intervals'
    roundoff = None
    if interval_check:
        roundoff = np.asarray(raw.get('displacement_roundoff_m'), float)
        expected = np.where(u != 0, .5*10.**(np.floor(np.log10(np.maximum(abs(u), 1e-300)))-6), 0.)
        if roundoff.shape != (n, 3) or not np.isfinite(roundoff).all() or not np.allclose(roundoff, expected, atol=0, rtol=1e-12):
            raise SolveError('Native displacement rounding intervals do not match E13.6 precision.')
    native = values["native_force_n"]
    stress = values["ip_stress_pa"]
    strain = values["ip_strain_tensor"].copy()
    strain[:, :, 3:] *= 2
    fixed = np.zeros((n, 3), bool)
    for s in case.supports:
        for d in s.dofs:
            fixed[s.node, d - 1] = True
    target = np.zeros((n, 3))
    if prescribed is not None:
        target = np.asarray(prescribed, float)
        if target.shape != (n, 3) or not np.isfinite(target).all() or np.any(target[~fixed]):
            raise SolveError("Prescribed values must belong to constrained solid DOFs.")
    loads = applied_forces(case)
    reaction = np.where(fixed, native - loads, 0.0)
    if element_materials is not None and len(element_materials) != ne:
        raise SolveError("Every solid element needs one material for verification.")
    if stiffness_pa is not None:
        if element_materials is not None:
            raise SolveError("Specify either one constant stiffness or per-element materials.")
        if stiffness_pa.shape not in ((6, 6), (ne, 6, 6)) or not np.isfinite(stiffness_pa).all():
            raise SolveError("Invalid print stiffness field.")
        matrices = [stiffness_pa]*ne if stiffness_pa.ndim == 2 else stiffness_pa
    else:
        matrices = ([elasticity(m) for m in element_materials] if element_materials is not None
                    else [elasticity(case.material)] * ne)
    internal = np.zeros((n, 3))
    energy = 0.0
    native_energy = 0.0
    kin = 0.0
    raw_kin = 0.0
    rounding_scale = 0.0
    constit = 0.0
    density = 0.0
    stress_scale = max(
        np.abs(stress).max(),
        np.abs(loads).sum() / max(np.ptp(x, axis=0).max() ** 2, 1e-300),
        1e-300,
    )
    strain_scale = max(
        np.abs(strain).max(), np.abs(u).max() / np.ptp(x, axis=0).max(), 1e-300
    )
    for e, row in enumerate(t):
        if e % 64 == 0:
            checkpoint()
        c = matrices[e]
        for q, l in enumerate(GAUSS):
            _, g, j = gradients(x[row], l)
            eps = strain_vector(u[row], g)
            sigma = stress[e, q]
            weight = j / 24
            discrepancy = np.abs(eps - strain[e, q])
            raw_kin = max(raw_kin, float(discrepancy.max()) / strain_scale)
            if roundoff is not None:
                bound = roundoff[row].T @ np.abs(g)
                eps_bound = np.array([bound[0,0], bound[1,1], bound[2,2],
                    bound[0,1]+bound[1,0], bound[1,2]+bound[2,1], bound[2,0]+bound[0,2]])
                rounding_scale = max(rounding_scale, float(eps_bound.max()) / strain_scale)
                discrepancy = np.maximum(discrepancy-eps_bound, 0.)
            kin = max(kin, float(discrepancy.max()) / strain_scale)
            constit = max(
                constit, float(np.max(np.abs(c @ strain[e, q] - sigma))) / stress_scale
            )
            tensor = np.array(
                [
                    [sigma[0], sigma[3], sigma[5]],
                    [sigma[3], sigma[1], sigma[4]],
                    [sigma[5], sigma[4], sigma[2]],
                ]
            )
            np.add.at(internal, row, (g @ tensor) * weight)
            energy += 0.5 * float(eps @ sigma) * weight
            native_energy += float(values["ip_energy_density_j_m3"][e, q]) * weight
            density = max(
                density,
                abs(
                    0.5 * float(strain[e, q] @ sigma)
                    - values["ip_energy_density_j_m3"][e, q]
                ),
            )
    loadscale = max(
        float(np.linalg.norm(loads, axis=1).sum()),
        float(np.linalg.norm(reaction, axis=1).sum()),
        1e-300,
    )
    length = float(np.ptp(x, axis=0).max())
    # Clapeyron work for a proportional ramp includes actuator/support work.
    work = 0.5 * float(np.sum(loads * u))
    if prescribed is not None:
        work += 0.5 * float(np.sum(reaction * target))
    escale = max(abs(energy), abs(native_energy), abs(work), 1e-300)
    checks = {
        "force_balance_relative": float(np.linalg.norm((loads + reaction).sum(axis=0)))
        / loadscale,
        "moment_balance_relative": float(
            np.linalg.norm(np.cross(x - x.mean(axis=0), loads + reaction).sum(axis=0))
        )
        / (loadscale * length),
        "fixed_displacement_relative": float(np.abs((u - target)[fixed]).max(initial=0))
        / max(float(np.abs(u).max()), 1e-300),
        "free_native_force_relative": float(
            np.abs((native - loads)[~fixed]).max(initial=0)
        )
        / loadscale,
        "free_internal_residual_relative": float(
            np.abs((internal - loads)[~fixed]).max(initial=0)
        )
        / loadscale,
        "reaction_from_stress_relative": float(
            np.abs((internal - loads - reaction)[fixed]).max(initial=0)
        )
        / loadscale,
        "constitutive_relative": constit,
        "kinematic_relative": kin,
        "integrated_energy_work_relative": abs(energy - work) / escale,
        "native_energy_work_relative": abs(native_energy - work) / escale,
        "energy_density_relative": density
        / max(float(np.abs(values["ip_energy_density_j_m3"]).max()), 1e-300),
    }
    nodal_vm, nodal_principal = stress_invariants(values["nodal_stress_pa"])
    ipvm, ipprincipal = stress_invariants(stress)
    result = {
        "schema_version": "1.0",
        "kind": "solid_result",
        "request_sha256": case_digest(case),
        "units": "SI",
        "stress_components": ["xx", "yy", "zz", "xy", "yz", "zx"],
        "strain_convention": "tensor shear in native archive; engineering shear for constitutive checks",
        "nodal_stress_location": "native FRD extrapolated/averaged nodal contours",
        "integration_point_stress_location": "native DAT four Gauss points per C3D10 (unaveraged)",
        "displacement_m": u.tolist(),
        "reaction_n": reaction.tolist(),
        "nodal_stress_pa": values["nodal_stress_pa"].tolist(),
        "nodal_von_mises_pa": nodal_vm.tolist(),
        "nodal_principal_pa": nodal_principal.tolist(),
        "ip_stress_pa": stress.tolist(),
        "ip_von_mises_pa": ipvm.tolist(),
        "ip_principal_pa": ipprincipal.tolist(),
        "strain_energy_j": energy,
        "native_strain_energy_j": native_energy,
        "external_work_half_j": work,
        "checks": checks,
        "passed": all(v <= CHECK_TOLERANCE for v in checks.values()),
        "warnings": [
            ("Linear elastic, small displacement, one connected isotropic solid body."
             if stiffness_pa is None else "Bonded orthotropic continuum, one build frame, small displacement."),
            "Nodal stress contours are extrapolated/averaged; inspect unaveraged integration-point results and mesh sensitivity.",
            "Displacement convergence does not certify peak stress near clamps, corners or point loads.",
        ],
    }
    if interval_check:
        result['precision_diagnostics'] = dict(
            kinematic_raw_relative=raw_kin, propagated_displacement_roundoff_relative=rounding_scale,
            kinematic_excess_relative=kin,
            method='componentwise absolute strain residual minus propagated native E13.6 displacement rounding intervals; same acceptance threshold')
        result['warnings'].append('Thin elements amplify printed displacement rounding. Kinematic verification uses explicit propagated intervals; local strain resolution requires mesh review.')
    checkpoint()
    return result
