"""Material-aware checks and stress-integrated force transfer for bonded bodies."""

import numpy as np
from .assemblies import assembly_topology
from .solids import GAUSS, gradients, applied_forces
from .solid_results import solid_result
from .io import case_digest
from .calculix import CHECK_TOLERANCE


def assembly_result(case, raw, *, prescribed=None):
    topology = assembly_topology(case)
    owners = topology["owners"]
    materials = [case.bodies[i].material for i in owners]
    result = solid_result(case.mechanical_case(), raw, element_materials=materials,
                          prescribed=prescribed)
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    u, stress = np.asarray(raw["displacement_m"]), np.asarray(raw["ip_stress_pa"])
    # Element contributions remain separate until each body's interface forces
    # have been recovered; global assembly would cancel the transmitted forces.
    internal = np.zeros((len(case.bodies), len(x), 3))
    energy, volume = np.zeros(len(case.bodies)), np.zeros(len(case.bodies))
    for e, row in enumerate(t):
        body = owners[e]
        for q, l in enumerate(GAUSS):
            _, g, jac = gradients(x[row], l)
            s = stress[e, q]
            tensor = np.array([[s[0], s[3], s[5]], [s[3], s[1], s[4]], [s[5], s[4], s[2]]])
            weight = jac / 24
            np.add.at(internal[body], row, g @ tensor * weight)
            volume[body] += weight
            energy[body] += raw["ip_energy_density_j_m3"][e][q] * weight
    loads, reactions = applied_forces(case), np.asarray(result["reaction_n"])
    scale = max(np.linalg.norm(loads, axis=1).sum(), np.linalg.norm(reactions, axis=1).sum(), 1e-300)
    length = float(np.ptp(x, axis=0).max())
    origin = x.mean(axis=0)
    # The native deck sums both sides. Recover each side's own consistent
    # mass load before taking the jump in stress-integrated nodal forces.
    body_loads = (case.body_acceleration.contributions(case)
                  if case.body_acceleration is not None else None)
    transferred = np.zeros_like(internal)
    bonds = []
    for bond in topology["bonds"]:
        a, b, nodes = bond["body_a_index"], bond["body_b_index"], bond["nodes"]
        fa, fb = internal[a, nodes], internal[b, nodes]
        if body_loads is not None:
            fa = fa - body_loads[a, nodes]
            fb = fb - body_loads[b, nodes]
        transferred[a, nodes] += fa
        transferred[b, nodes] += fb
        residual = float(np.linalg.norm(fa + fb, axis=1).max()) / scale
        result["checks"]["bond_" + bond["name"] + "_action_reaction_relative"] = residual
        bonds.append(dict(name=bond["name"], body_a=bond["body_a"], body_b=bond["body_b"],
                          nodes=nodes, face_count=len(bond["face_pairs"]),
                          force_on_a_n=fa.sum(axis=0).tolist(), force_on_b_n=fb.sum(axis=0).tolist(),
                          moment_on_a_nm=np.cross(x[nodes] - origin, fa).sum(axis=0).tolist(),
                          moment_on_b_nm=np.cross(x[nodes] - origin, fb).sum(axis=0).tolist(),
                          node_force_on_a_n=fa.tolist(), node_force_on_b_n=fb.tolist(),
                          action_reaction_relative=residual,
                          continuity="identical displacement DOFs at shared interface nodes"))
    bodies = []
    for i, body in enumerate(case.bodies):
        nodes = sorted(topology["body_nodes"][i])
        applied = loads[nodes].copy()
        if body_loads is not None:
            for bond in topology["bonds"]:
                if i in (bond["body_a_index"], bond["body_b_index"]):
                    applied[np.searchsorted(nodes, bond["nodes"])] = body_loads[i, bond["nodes"]]
        external = applied + reactions[nodes] + transferred[i, nodes]
        force_residual = float(np.linalg.norm(external.sum(axis=0))) / scale
        moment_residual = float(np.linalg.norm(np.cross(x[nodes] - origin, external).sum(axis=0))) / (scale * length)
        result["checks"]["body_" + body.name + "_force_balance_relative"] = force_residual
        result["checks"]["body_" + body.name + "_moment_balance_relative"] = moment_residual
        bodies.append(dict(name=body.name, material=body.material.model_dump(mode="json"),
                           elements=len(body.elements), nodes=len(nodes), volume_m3=float(volume[i]),
                           strain_energy_j=float(energy[i]),
                           max_displacement_m=float(np.linalg.norm(u[nodes], axis=1).max()),
                           max_ip_von_mises_pa=float(np.max(np.asarray(result["ip_von_mises_pa"])[body.elements])),
                           applied_force_n=applied.sum(axis=0).tolist(),
                           support_reaction_n=reactions[nodes].sum(axis=0).tolist(),
                           interface_force_n=transferred[i, nodes].sum(axis=0).tolist(),
                           force_balance_relative=force_residual, moment_balance_relative=moment_residual))
    # Nodal FRD stresses average across material boundaries. Preserve them only
    # in the native evidence; the assembly result/export/view uses actual IPs.
    for key in ("nodal_stress_pa", "nodal_von_mises_pa", "nodal_principal_pa", "nodal_stress_location"):
        result.pop(key)
    result.update(kind="bonded_assembly_result", request_sha256=case_digest(case),
                  element_body_index=owners.tolist(), bodies=bodies, bonds=bonds,
                  moment_origin_m=origin.tolist(),
                  passed=all(v <= CHECK_TOLERANCE for v in result["checks"].values()),
                  warnings=[
                      "Linear elastic, small displacement, conforming perfect bonds; no separation, sliding, adhesive thickness or bond-failure prediction.",
                      "Bond forces are recovered consistent nodal forces from each body's volume stress integration, not pointwise tractions.",
                      "Stress is unaveraged at four integration points per C3D10; nodal stress averaging across material boundaries is not used.",
                      "Shared nodes enforce displacement continuity by construction; this does not independently qualify a nonmatching tie/contact algorithm.",
                      "Physical consistency does not replace mesh convergence or material/connection qualification.",
                  ])
    return result
