"""Roundoff bounds for independently recovered fields, never physical tolerances."""

import numpy as np
from .beam_archives import _same
from .solids import GAUSS, gradients, elasticity, applied_forces
from .assemblies import assembly_topology
from .calculix import CHECK_TOLERANCE


def same_thermoelastic_result(case, raw, computed, stored):
    """Near-zero residuals must not define their own floating-point error scale.

    Bounds use absolute operands from the verified case/native output. They do
    not use stored values or alter any independently recomputed physical gate.
    Native temperature, displacement, stress and total strain keep the standard
    scalar comparison. Every displayed/exported value is recomputed.
    """
    x, tet, u = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra), np.asarray(raw["displacement_m"])
    temperature, stress = np.asarray(case.temperature_k), np.asarray(raw["ip_stress_pa"])
    owners = assembly_topology(case)["owners"]
    temp_op, strain_op, stress_op, density_op, force_op, energy_op, volume = 0., 0., 0., 0., 0., 0., 0.
    for e, row in enumerate(tet):
        body = case.bodies[owners[e]]
        c = elasticity(body.material)
        for q, point in enumerate(GAUSS):
            n, g, jac = gradients(x[row], point)
            w = jac/24
            T = float(abs(n) @ abs(temperature[row]))+abs(case.reference_temperature_k)
            # Engineering shear sums two displacement-gradient components.
            eps = 2*float(np.max(abs(u[row]).T @ abs(g))) + abs(body.expansion_per_k)*T
            sigma = float(abs(stress[e, q]).max())
            temp_op, strain_op = max(temp_op, T), max(strain_op, eps)
            stress_op = max(stress_op, float(np.max(np.sum(abs(c), axis=1)))*eps)
            density_op = max(density_op, 6*eps*sigma)
            force_op += 3*float(abs(g).sum())*sigma*w
            energy_op += (6*eps*sigma+abs(raw["ip_energy_density_j_m3"][e][q]))*w
            volume += w
    loads = applied_forces(case)
    force_scale = max(float(np.linalg.norm(loads, axis=1).sum()), float(np.linalg.norm(computed["reaction_n"], axis=1).sum()))
    force_op += float(abs(loads).sum())+float(abs(np.asarray(raw["native_force_n"])).sum())
    energy_op += float(np.sum(abs(loads)*abs(u)))
    force_limit = 1e-7+CHECK_TOLERANCE*force_scale
    length = float(np.ptp(x, axis=0).max())
    # A conservative accumulation bound for small matrix operations plus all
    # element contributions. Its scale comes only from verified operands.
    factor = 256*np.finfo(float).eps*max(1, len(tet))
    strain_b, stress_b, force_b = factor*strain_op, factor*stress_op, factor*force_op
    energy_b, density_b = factor*energy_op, factor*density_op
    error_bounds = {}
    for key in computed["errors"]:
        if key.endswith("_pa"): bound = stress_b
        elif key.endswith("_j_m3"): bound = density_b
        elif key.endswith("_nm"): bound = force_b*length
        elif key.endswith("_n"): bound = force_b
        elif key.endswith("_j"): bound = energy_b
        elif key.endswith("_m"): bound = factor*float(abs(u).max())
        else: bound = strain_b
        error_bounds[key] = bound
    tolerances = dict(ip_temperature_k=factor*temp_op, ip_position_m=factor*float(abs(x).max()),
        ip_thermal_strain_engineering=strain_b, ip_elastic_strain_engineering=strain_b,
        strain_energy_j=energy_b, native_strain_energy_j=energy_b, thermal_strain_work_j=energy_b,
        external_work_j=energy_b, volume_m3=factor*volume,
        force_on_a_n=force_b, force_on_b_n=force_b, node_force_on_a_n=force_b, node_force_on_b_n=force_b,
        moment_on_a_nm=force_b*length, moment_on_b_nm=force_b*length,
        applied_force_n=force_b, support_reaction_n=force_b, interface_force_n=force_b,
        action_reaction_error_n=force_b, action_reaction_relative=CHECK_TOLERANCE*force_b/force_limit,
        force_balance_relative=CHECK_TOLERANCE*force_b/force_limit,
        moment_balance_relative=CHECK_TOLERANCE*force_b/force_limit)

    def same(a, b, path=(), allowance=1e-12):
        if isinstance(a, (bool, str)):
            return type(a) is type(b) and a == b
        if isinstance(a, dict):
            return isinstance(b, dict) and a.keys() == b.keys() and all(
                same(v, b[k], path+(k,), tolerances.get(k, allowance)) for k, v in a.items())
        if isinstance(a, list):
            return isinstance(b, list) and len(a) == len(b) and all(same(v, w, path, allowance) for v, w in zip(a, b))
        if len(path) == 2 and path[0] in {"errors", "error_limits", "checks"}:
            key = path[1]
            allowance = error_bounds[key]
            if path[0] == "checks":
                allowance = 2*allowance/computed["error_limits"][key]*(1+abs(computed["checks"][key]))
            elif path[0] == "error_limits":
                allowance *= CHECK_TOLERANCE
        return np.isfinite(allowance) and _same(a, b, absolute=max(1e-12, allowance))

    return same(computed, stored)
