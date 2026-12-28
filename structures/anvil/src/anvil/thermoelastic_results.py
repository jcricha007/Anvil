"""Independent thermal strain, stress, force and virtual-work recovery."""

import numpy as np
from .assemblies import assembly_topology
from .solids import GAUSS, gradients, strain_vector, elasticity, applied_forces, stress_invariants
from .models import SolveError
from .calculix import CHECK_TOLERANCE
from .io import case_digest


def thermoelastic_result(case, raw):
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    nn, ne, nb = len(x), len(t), len(case.bodies)
    values = {}
    for key, shape in {"displacement_m": (nn, 3), "native_force_n": (nn, 3),
            "ip_stress_pa": (ne, 4, 6), "ip_strain_tensor": (ne, 4, 6),
            "ip_energy_density_j_m3": (ne, 4), "nodal_stress_pa": (nn, 6)}.items():
        v = np.asarray(raw.get(key), dtype=float)
        if v.shape != shape or not np.isfinite(v).all():
            raise SolveError("Invalid native thermoelastic field: " + key)
        values[key] = v
    topology = assembly_topology(case)
    owners = topology["owners"]
    u, native, stress = values["displacement_m"], values["native_force_n"], values["ip_stress_pa"]
    total = values["ip_strain_tensor"].copy()
    total[:, :, 3:] *= 2
    temperature = np.asarray(case.temperature_k)
    fixed = np.zeros((nn, 3), dtype=bool)
    for support in case.supports:
        fixed[support.node, np.asarray(support.dofs)-1] = True
    loads = applied_forces(case)
    reaction = np.where(fixed, native-loads, 0.)
    body_internal = np.zeros((nb, nn, 3))
    elastic, thermal = np.zeros_like(total), np.zeros_like(total)
    ip_temperature, positions = np.zeros((ne, 4)), np.zeros((ne, 4, 3))
    body_energy, volume = np.zeros(nb), np.zeros(nb)
    thermal_work, strain_work, native_energy = 0., 0., 0.
    kin_error, constit_error, density_error = 0., 0., 0.
    strain_scale, cancellation_scale = 0., 0.
    for e, row in enumerate(t):
        body_index = owners[e]
        body = case.bodies[body_index]
        c = elasticity(body.material)
        for q, point in enumerate(GAUSS):
            n, g, jac = gradients(x[row], point)
            w = jac/24
            positions[e, q], ip_temperature[e, q] = n @ x[row], n @ temperature[row]
            thermal[e, q, :3] = body.expansion_per_k*(ip_temperature[e, q]-case.reference_temperature_k)
            eps = strain_vector(u[row], g)
            elastic[e, q] = total[e, q]-thermal[e, q]
            sigma = stress[e, q]
            kin_error = max(kin_error, float(abs(eps-total[e, q]).max()))
            constit_error = max(constit_error, float(abs(c @ elastic[e, q]-sigma).max()))
            strain_scale = max(strain_scale, float(abs(total[e, q]).max()), float(abs(thermal[e, q]).max()))
            # DAT prints six decimal places in scientific notation. Subtracting
            # thermal strain can leave tiny elastic strain; allow only the
            # stress uncertainty implied by rounding the native total strain.
            cancellation_scale = max(cancellation_scale,
                float(np.max(abs(c) @ abs(total[e, q]))))
            tensor = np.array([[sigma[0], sigma[3], sigma[5]],
                               [sigma[3], sigma[1], sigma[4]],
                               [sigma[5], sigma[4], sigma[2]]])
            np.add.at(body_internal[body_index], row, g @ tensor*w)
            density = .5*float((eps-thermal[e, q]) @ sigma)
            body_energy[body_index] += density*w
            volume[body_index] += w
            native_energy += values["ip_energy_density_j_m3"][e, q]*w
            density_error = max(density_error,
                abs(.5*float(elastic[e, q] @ sigma)-values["ip_energy_density_j_m3"][e, q]))
            thermal_work += float(thermal[e, q] @ sigma)*w
            strain_work += float(eps @ sigma)*w
    internal = body_internal.sum(axis=0)
    force_scale = max(float(np.linalg.norm(loads, axis=1).sum()), float(np.linalg.norm(reaction, axis=1).sum()))
    force_limit = 1e-7 + CHECK_TOLERANCE*force_scale
    length = float(np.ptp(x, axis=0).max())
    origin = x.mean(axis=0)
    external_work = float(np.sum(loads*u))
    energy = float(body_energy.sum())
    energy_scale = max(abs(2*energy)+abs(thermal_work)+abs(external_work), abs(2*native_energy))
    energy_limit = 1e-10 + CHECK_TOLERANCE*energy_scale
    stress_scale = float(abs(stress).max())
    density_scale = float(abs(values["ip_energy_density_j_m3"]).max())
    errors, limits = {}, {}

    def check(name, error, limit):
        errors[name], limits[name] = float(error), float(limit)

    check("kinematic_strain", kin_error, 1e-12+CHECK_TOLERANCE*strain_scale)
    check("constitutive_stress_pa", constit_error, 1e-4+CHECK_TOLERANCE*stress_scale+2e-6*cancellation_scale)
    check("energy_density_j_m3", density_error, 1e-8+CHECK_TOLERANCE*density_scale+2e-6*strain_scale*stress_scale)
    check("fixed_displacement_m", abs(u[fixed]).max(initial=0), 1e-12+CHECK_TOLERANCE*float(abs(u).max()))
    check("free_native_force_n", abs((native-loads)[~fixed]).max(initial=0), force_limit)
    check("free_internal_force_n", abs((internal-loads)[~fixed]).max(initial=0), force_limit)
    check("reaction_from_stress_n", abs((internal-loads-reaction)[fixed]).max(initial=0), force_limit)
    check("force_balance_n", np.linalg.norm((loads+reaction).sum(axis=0)), force_limit)
    check("moment_balance_nm", np.linalg.norm(np.cross(x-origin, loads+reaction).sum(axis=0)), force_limit*length)
    check("virtual_work_j", abs(strain_work-external_work), energy_limit)
    check("thermal_energy_work_j", abs(2*energy+thermal_work-external_work), energy_limit)
    check("native_energy_j", abs(energy-native_energy), energy_limit)
    check("maximum_total_strain", abs(total).max(), .01)
    transferred = np.zeros_like(body_internal)
    bonds = []
    for bond in topology["bonds"]:
        a, b, nodes = bond["body_a_index"], bond["body_b_index"], bond["nodes"]
        fa, fb = body_internal[a, nodes], body_internal[b, nodes]
        transferred[a, nodes] += fa
        transferred[b, nodes] += fb
        error = float(np.linalg.norm(fa+fb, axis=1).max())
        check("bond_"+bond["name"]+"_action_reaction_n", error, force_limit)
        bonds.append(dict(name=bond["name"], body_a=bond["body_a"], body_b=bond["body_b"],
            nodes=nodes, face_count=len(bond["face_pairs"]), node_force_on_a_n=fa.tolist(), node_force_on_b_n=fb.tolist(),
            force_on_a_n=fa.sum(axis=0).tolist(), force_on_b_n=fb.sum(axis=0).tolist(),
            moment_on_a_nm=np.cross(x[nodes]-origin, fa).sum(axis=0).tolist(),
            moment_on_b_nm=np.cross(x[nodes]-origin, fb).sum(axis=0).tolist(),
            action_reaction_error_n=error, action_reaction_relative=error/force_limit*CHECK_TOLERANCE))
    vm, principal = stress_invariants(stress)
    bodies = []
    for i, body in enumerate(case.bodies):
        nodes = sorted(topology["body_nodes"][i])
        external = loads[nodes]+reaction[nodes]+transferred[i, nodes]
        force_error = float(np.linalg.norm(external.sum(axis=0)))
        moment_error = float(np.linalg.norm(np.cross(x[nodes]-origin, external).sum(axis=0)))
        check("body_"+body.name+"_force_balance_n", force_error, force_limit)
        check("body_"+body.name+"_moment_balance_nm", moment_error, force_limit*length)
        bodies.append(dict(name=body.name, material=body.material.model_dump(mode="json"),
            expansion_per_k=body.expansion_per_k, reference_temperature_k=case.reference_temperature_k,
            minimum_temperature_k=float(temperature[nodes].min()), maximum_temperature_k=float(temperature[nodes].max()),
            elements=len(body.elements), nodes=len(nodes), volume_m3=float(volume[i]), strain_energy_j=float(body_energy[i]),
            max_displacement_m=float(np.linalg.norm(u[nodes], axis=1).max()), max_ip_von_mises_pa=float(vm[body.elements].max()),
            applied_force_n=loads[nodes].sum(axis=0).tolist(), support_reaction_n=reaction[nodes].sum(axis=0).tolist(),
            interface_force_n=transferred[i, nodes].sum(axis=0).tolist(),
            force_balance_relative=force_error/force_limit*CHECK_TOLERANCE,
            moment_balance_relative=moment_error/(force_limit*length)*CHECK_TOLERANCE))
    checks = {key: errors[key]/limits[key] for key in errors}
    return dict(schema_version="1.0", kind="thermoelastic_solid_result", units="SI", request_sha256=case_digest(case),
        thermal_request_sha256=case.thermal_request_sha256, thermal_report_sha256=case.thermal_report_sha256,
        reference_temperature_k=case.reference_temperature_k, temperature_k=case.temperature_k,
        displacement_m=u.tolist(), reaction_n=reaction.tolist(), ip_stress_pa=stress.tolist(),
        ip_von_mises_pa=vm.tolist(), ip_principal_pa=principal.tolist(), ip_temperature_k=ip_temperature.tolist(),
        ip_position_m=positions.tolist(), ip_total_strain_engineering=total.tolist(),
        ip_thermal_strain_engineering=thermal.tolist(), ip_elastic_strain_engineering=elastic.tolist(),
        strain_energy_j=energy, native_strain_energy_j=float(native_energy),
        thermal_strain_work_j=thermal_work, external_work_j=external_work,
        element_body_index=owners.tolist(), bodies=bodies, bonds=bonds, moment_origin_m=origin.tolist(),
        errors=errors, error_limits=limits, checks=checks,
        passed=all(np.isfinite(v) and v <= 1 for v in checks.values()), warnings=[
            "Sequential one-way steady thermal to small-strain isotropic elasticity; no thermal feedback or geometric/material nonlinearity.",
            "Identical node order, quadratic mesh and body/interface partition; no interpolation or nearest-node transfer.",
            "Each body has constant E, nu and expansion coefficient; all bodies share one initial stress-free reference temperature.",
            "C3D10 temperatures use quadratic interpolation. Thermal gradients require mesh sensitivity; a passed consistency check is not an accuracy certificate.",
            "Native total strain includes thermal strain. Elastic strain subtracts alpha*(T-Tref) on the normal components; shear strains here use engineering convention.",
            "Elastic energy obeys 2U + integral(sigma:epsilon_thermal) = applied force work, not the mechanical-only energy identity.",
            "Stress is unaveraged at four integration points. Thermal and total strain above 1% are outside this bounded linear workflow.",
        ])
