"""Independent volume/surface heat integration from native nodal temperature."""

import numpy as np
from .models import SolveError
from .solids import GAUSS, gradients, surface_quadrature
from .assemblies import assembly_topology
from .thermal_solids import prescribed_temperatures
from .io import case_digest

RELATIVE_HEAT_TOLERANCE = 1e-6
ABSOLUTE_HEAT_TOLERANCE_W = 1e-8
TEMPERATURE_TOLERANCE_K = 1e-7


def thermal_solid_result(case, raw):
    return thermal_balance_fields(case, raw)


def thermal_balance_fields(case, raw, *, storage_w=None):
    """Evaluate steady or backward-Euler heat balance, without solving a system.

    storage_w contains independently integrated consistent nodal heat-storage
    rates, partitioned by body. The steady result format stays unchanged.
    """
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    T = np.asarray(raw.get("temperature_k"), dtype=float)
    if T.shape != (len(x),) or not np.isfinite(T).all() or T.min() < 0 or T.max() > 10000:
        raise SolveError("Expected one finite physical Kelvin temperature per thermal node (0–10000 K).")
    topology = assembly_topology(case)
    owners = topology["owners"]
    nb, nn, ne = len(case.bodies), len(x), len(t)
    internal, sources, natural = (np.zeros((nb, nn)) for _ in range(3))
    flux, position, ip_temperature = np.zeros((ne, 4, 3)), np.zeros((ne, 4, 3)), np.zeros((ne, 4))
    volume, dissipation = np.zeros(nb), np.zeros(nb)
    for e, row in enumerate(t):
        body = owners[e]
        material = case.bodies[body]
        for q, l in enumerate(GAUSS):
            n, g, jac = gradients(x[row], l)
            weight = jac/24
            gradT = g.T @ (T[row]-T[row[0]])
            flux[e, q] = -material.conductivity_w_mk*gradT
            position[e, q], ip_temperature[e, q] = n @ x[row], n @ T[row]
            np.add.at(internal[body], row, -g @ flux[e, q]*weight)
            np.add.at(sources[body], row, n*material.heat_source_w_m3*weight)
            volume[body] += weight
            dissipation[body] += material.conductivity_w_mk * float(gradT @ gradT)*weight
    if not np.isfinite(ip_temperature).all() or ip_temperature.min() < 0 or ip_temperature.max() > 10000:
        raise SolveError("Recovered integration-point temperature is outside 0–10000 K.")
    boundary_rows = []
    for bc in case.boundaries:
        rate, area, weighted_T = 0., 0., 0.
        for pair in case.mesh.face_regions[bc.region]:
            body = owners[pair[0]]
            for nodes, n, normal, w in surface_quadrature(case.mesh, pair):
                weight = float(np.linalg.norm(normal))*w
                temperature = float(n @ T[nodes])
                area += weight
                weighted_T += temperature*weight
                if bc.kind == "temperature":
                    continue
                density = (bc.inward_flux_w_m2 if bc.kind == "heat_flux"
                           else bc.coefficient_w_m2k*(bc.ambient_temperature_k-temperature))
                np.add.at(natural[body], nodes, n*density*weight)
                rate += density*weight
        boundary_rows.append(dict(region=bc.region, kind=bc.kind, area_m2=area,
                                  mean_temperature_k=weighted_T/area,
                                  imposed_heat_into_solid_w=None if bc.kind == "temperature" else rate))
    transient = storage_w is not None
    storage = np.zeros((nb, nn)) if storage_w is None else np.asarray(storage_w)
    if storage.shape != (nb, nn) or not np.isfinite(storage).all():
        raise SolveError("Invalid independently integrated heat storage.")
    body_residual = internal+storage-sources-natural
    residual = body_residual.sum(axis=0)
    prescribed = prescribed_temperatures(case)
    fixed = np.zeros(nn, dtype=bool)
    fixed[list(prescribed)] = True
    reaction = np.where(fixed, residual, 0.)
    # Mixed absolute/relative gates retain a meaningful no-heat/uniform limit.
    heat_scale = max(float(np.abs(sources).sum()), float(np.abs(natural).sum()),
                     float(np.abs(reaction).sum()), float(np.abs(internal).sum()), float(np.abs(storage).sum()), 0.)
    heat_limit = ABSOLUTE_HEAT_TOLERANCE_W + RELATIVE_HEAT_TOLERANCE*heat_scale
    errors = dict(temperature_bc_error_k=max((abs(T[i]-v) for i, v in prescribed.items()), default=0.),
                  free_heat_residual_w=float(np.max(abs(residual[~fixed]), initial=0)),
                  heat_balance_error_w=abs(float(sources.sum()+natural.sum()+reaction.sum()-storage.sum())))
    limits = dict(temperature_bc_error_k=TEMPERATURE_TOLERANCE_K,
                  free_heat_residual_w=heat_limit, heat_balance_error_w=heat_limit)
    interfaces, interface_heat = [], np.zeros((nb, nn))
    for bond in topology["bonds"]:
        a, b, nodes = bond["body_a_index"], bond["body_b_index"], bond["nodes"]
        qa, qb = body_residual[a, nodes], body_residual[b, nodes]
        interface_heat[a, nodes] += qa
        interface_heat[b, nodes] += qb
        error = float(np.max(abs(qa+qb), initial=0))
        key = "interface_"+bond["name"]+"_heat_balance_error_w"
        errors[key], limits[key] = error, heat_limit
        interfaces.append(dict(name=bond["name"], body_a=bond["body_a"], body_b=bond["body_b"],
            nodes=nodes, node_heat_into_a_w=qa.tolist(), node_heat_into_b_w=qb.tolist(),
            heat_into_a_w=float(qa.sum()), heat_into_b_w=float(qb.sum()),
            action_reaction_error_w=error, face_count=len(bond["face_pairs"])))
    bodies = []
    for i, body in enumerate(case.bodies):
        nodes = sorted(topology["body_nodes"][i])
        body_reaction = float(reaction[nodes].sum())
        balance = abs(float(sources[i].sum()+natural[i].sum()+interface_heat[i].sum()+body_reaction-storage[i].sum()))
        key = "body_"+body.name+"_heat_balance_error_w"
        errors[key], limits[key] = balance, heat_limit
        bodies.append(dict(name=body.name, conductivity_w_mk=body.conductivity_w_mk,
            volume_m3=float(volume[i]), elements=len(body.elements),
            minimum_temperature_k=float(T[nodes].min()), maximum_temperature_k=float(T[nodes].max()),
            generated_heat_w=float(sources[i].sum()), natural_boundary_heat_into_body_w=float(natural[i].sum()),
            prescribed_temperature_heat_into_body_w=body_reaction,
            interface_heat_into_body_w=float(interface_heat[i].sum()), heat_balance_error_w=balance,
            max_ip_heat_flux_w_m2=float(np.linalg.norm(flux[body.elements], axis=2).max())))
        if transient:
            bodies[-1]["stored_heat_rate_w"] = float(storage[i].sum())
    return dict(schema_version="1.0", kind="steady_thermal_solid_result", units="SI",
        request_sha256=case_digest(case), temperature_k=T.tolist(),
        prescribed_temperature_heat_into_solid_w=reaction.tolist(),
        ip_position_m=position.tolist(), ip_temperature_k=ip_temperature.tolist(),
        ip_heat_flux_w_m2=flux.tolist(), element_body_index=owners.tolist(),
        generated_heat_w=float(sources.sum()), natural_boundary_heat_into_solid_w=float(natural.sum()),
        prescribed_temperature_heat_total_w=float(reaction.sum()),
        conduction_dissipation_w_k=float(dissipation.sum()), bodies=bodies, interfaces=interfaces,
        boundaries=boundary_rows, checks=errors, check_limits=limits,
        passed=all(np.isfinite(v) and v <= limits[k] for k, v in errors.items()),
        warnings=[
            "Steady isotropic conduction on straight-sided quadratic tetrahedra; temperatures in Kelvin.",
            "Positive boundary/interface heat rates enter the named body; positive volumetric source generates heat.",
            "Interface rates are consistent nodal heat rates with body source/boundary contributions removed, not pointwise flux densities.",
            "Heat flux is independently recovered at four integration points from native nodal temperature; it is not a native unaveraged flux field.",
            "Perfect thermal contact shares temperature DOFs. No thermal contact resistance, radiation, transient heat storage or thermoelastic solve is included.",
            "Heat balance verifies the discrete solution; mesh convergence and material qualification remain necessary.",
        ])
