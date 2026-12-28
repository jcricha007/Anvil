"""Through-thickness recovery on a flat, constant-thickness Anvil S8 patch."""
import numpy as np

from .airframe_shell_native import read_airframe_shell_run
from .io import case_digest
from .shell_models import G, W, shape8
from .coreweave_review import digest


def recover_patch(case, stress_pa, patch_name, axes):
    patch = next((p for p in case.patches if p.name == patch_name), None)
    if not patch:
        raise ValueError('Unknown patch.')
    basis = np.asarray(axes, float)
    if (basis.shape != (3, 3) or not np.isfinite(basis).all() or
            not np.allclose(basis @ basis.T, np.eye(3), atol=3e-8, rtol=0) or np.linalg.det(basis) < 0):
        raise ValueError('Use right-handed orthonormal zone axes.')
    ids = np.asarray(patch.elements)
    xyz = np.asarray(case.nodes)[np.asarray(case.quads)[ids]]
    z = basis[2]
    if (np.max(np.linalg.norm(np.asarray(case.directors)[ids] - z, axis=2)) > 1e-7
            or np.ptp(xyz @ z) > 1e-8):
        raise ValueError('Patch must be flat with directors aligned to positive zone z.')
    stress = np.asarray(stress_pa, float)
    if stress.shape != (len(case.quads), 27, 6) or not np.isfinite(stress).all():
        raise ValueError('Expected all 27 global stress tensors for every element.')
    # Solver point order is t, s, r with r fastest. Tensor order xx yy zz xy xz yz.
    v = stress[ids].reshape(len(ids), 3, 9, 6)
    tensor = v[..., [[0, 3, 4], [3, 1, 5], [4, 5, 2]]]
    local = basis[:2] @ tensor @ basis[:2].T
    components = local[..., [0, 1, 0], [0, 1, 1]]
    half = patch.thickness_m/2
    membrane = np.einsum('k,ekij->eij', W*half, components)
    moment = np.einsum('k,ekij->eij', W*G*half**2, components)
    values = np.concatenate((membrane, moment), axis=2)
    positions, weights = [], []
    for j, s in enumerate(G):
        for i, r in enumerate(G):
            n, dn = shape8(r, s)
            positions.append(n @ xyz)
            jac = xyz.transpose(0, 2, 1) @ dn
            weights.append(np.cross(jac[:, :, 0], jac[:, :, 1]) @ z * W[i]*W[j])
    weights = np.stack(weights, axis=1)
    if np.any(weights <= 0) or not np.isfinite(values).all():
        raise ValueError('Invalid orientation or recovered stress field.')
    return dict(elements=ids, xyz=xyz, positions=np.stack(positions, axis=1),
                area_weights=weights, values=values, thickness_m=patch.thickness_m)


def checked_patch(directory, patch_name, axes):
    loaded = read_airframe_shell_run(directory)
    case = loaded['case']
    data = recover_patch(case, loaded['result']['ip_stress_pa'], patch_name, axes)
    data.update(case=case_digest(case), evidence=digest(loaded['report']), patch=patch_name,
                mesh=digest([case.nodes, case.quads, case.directors]), axes=axes)
    return data
