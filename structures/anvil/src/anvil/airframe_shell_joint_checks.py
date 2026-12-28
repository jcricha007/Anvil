"""Independent shell expansion-sharing and rigid-knot kinematic checks.

CalculiX 2.23 expands each director/thickness group at an original shell node
separately. Distinct groups form a seven-DOF knot: translation, rotation and
uniform expansion (manual section 6.2.14). Original-node translations alone
cannot prove that these groups have a common rotation.
"""
import numpy as np

from .airframe_shell_models import element_patches
from .models import SolveError
from .shell_native import _rounding


def _expansion_groups(case, native, owners, checkpoint):
    """Bind smooth shared nodes to shared expanded IDs, not coincident copies."""
    groups = [[] for _ in case.nodes]
    identities = {}
    for element, (row, normals, cell, patch) in enumerate(zip(
            case.quads, case.directors, native['elements'], element_patches(case))):
        checkpoint()
        for local, (node, normal) in enumerate(zip(row, normals)):
            normal = np.asarray(normal)
            matches = [i for i, group in enumerate(groups[node])
                       if group['thickness'] == patch.thickness_m
                       and np.linalg.norm(group['normal'] - normal) <= 1e-10]
            if len(matches) > 1:
                raise SolveError('Ambiguous shell expansion director group.')
            if matches:
                index = matches[0]
            else:
                index = len(groups[node])
                groups[node].append(dict(normal=normal, thickness=patch.thickness_m, children={}))
            group = groups[node][index]
            positions = ((local, -1), (local + 4, 1), (local + 16, 0)) if local < 4 else (
                (local + 4, -1), (local + 8, 1))
            for position, level in positions:
                ident = int(cell[position])
                if ident < 0 or ident >= len(owners) or owners[ident] != node:
                    raise SolveError('Invalid shell expansion ownership at a joint.')
                previous = group['children'].setdefault(level, ident)
                if previous != ident:
                    raise SolveError('Smooth shell elements do not share the same expanded nodes.')
                identity = (node, index, level)
                if ident in identities and identities[ident] != identity:
                    raise SolveError('Distinct shell director/thickness groups alias an expanded node.')
                identities[ident] = identity
    if set(identities) != set(range(len(owners))):
        raise SolveError('Unbound shell expansion nodes in joint evidence.')
    return groups


def joint_checks(case, native, exact_expanded, owners, *, checkpoint=lambda: None):
    """Return ``(checks, precision_diagnostics)`` for a verified field reader.

    Residual acceptance uses 2e-4 relative to local through-thickness motion.
    ``maximum_joint_rotation_rad`` is an upper bound and uses a .01-rad limit.
    The caller binds geometry/materials and checks equilibrium and energy.
    This helper also enforces clamped rotation on smooth, single-group nodes.
    """
    points = np.asarray(case.nodes)
    exact_expanded = np.asarray(exact_expanded)
    owners = np.asarray(owners)
    if owners.shape != (len(exact_expanded),) or exact_expanded.shape != (len(native['DISP']), 3):
        raise SolveError('Invalid expanded shell joint field dimensions.')
    groups = _expansion_groups(case, native, owners, checkpoint)
    fixed = set(case.clamped_nodes)
    checks = dict(joint_kinematic_relative=0., clamped_rotation_relative=0., maximum_joint_rotation_rad=0.)
    diagnostics = dict(joint_kinematic_raw_relative=0., joint_kinematic_roundoff_relative=0.,
                       clamped_rotation_raw_relative=0., clamped_rotation_roundoff_relative=0.,
                       maximum_joint_rotation_raw_rad=0., maximum_joint_rotation_roundoff_rad=0.,
                       checked_joint_nodes=0, checked_clamped_nodes=0)
    for node, families in enumerate(groups):
        checkpoint()
        knot = len(families) > 1
        if not knot and node not in fixed:
            continue
        ids = sorted(ident for group in families for ident in group['children'].values())
        arms = exact_expanded[ids] - points[node]
        response = (native['DISP'][ids] - native['u'][node]).ravel()
        error_bounds = (_rounding(native['DISP'][ids]) + _rounding(native['u'][node], 6)).ravel()
        scale = max(float(np.abs(response).max()), 1e-30)
        # omega x arm, followed by isotropic knot dilation. The original DAT
        # translation is prescribed evidence, rather than another fitted DOF.
        rotation = np.zeros((len(ids), 3, 3))
        rotation[:, 0, 1] = arms[:, 2]
        rotation[:, 0, 2] = -arms[:, 1]
        rotation[:, 1, 0] = -arms[:, 2]
        rotation[:, 1, 2] = arms[:, 0]
        rotation[:, 2, 0] = arms[:, 1]
        rotation[:, 2, 1] = -arms[:, 0]
        matrix = np.column_stack((rotation.reshape(-1, 3), arms.ravel()))
        if knot:
            if np.linalg.matrix_rank(matrix, tol=np.linalg.norm(matrix) * 1e-12) != 4:
                raise SolveError('Joint directors do not resolve a common three-axis rotation.')
            inverse = np.linalg.pinv(matrix, rcond=1e-12)
            coefficients = inverse @ response
            coefficient_bounds = np.abs(inverse) @ error_bounds
            raw_rotation = float(np.linalg.norm(coefficients[:3]))
            rotation_bound = float(np.linalg.norm(coefficient_bounds[:3]))
            checks['maximum_joint_rotation_rad'] = max(checks['maximum_joint_rotation_rad'], raw_rotation + rotation_bound)
            diagnostics['maximum_joint_rotation_raw_rad'] = max(diagnostics['maximum_joint_rotation_raw_rad'], raw_rotation)
            diagnostics['maximum_joint_rotation_roundoff_rad'] = max(diagnostics['maximum_joint_rotation_roundoff_rad'], rotation_bound)
            diagnostics['checked_joint_nodes'] += 1
        # Fully clamped nodes may still dilate across their thickness. Allowing
        # a rotation in this fit would silently weaken the six-DOF clamp.
        if node in fixed:
            matrix = arms.reshape(-1, 1)
            label = 'clamped_rotation'
            diagnostics['checked_clamped_nodes'] += 1
        else:
            label = 'joint_kinematic'
        inverse = np.linalg.pinv(matrix, rcond=1e-12)
        projection = np.eye(len(response)) - matrix @ inverse
        residual = np.abs(projection @ response)
        propagated = np.abs(projection) @ error_bounds
        excess = np.maximum(residual - propagated, 0)
        checks[label + '_relative'] = max(checks[label + '_relative'], float(excess.max()) / scale)
        diagnostics[label + '_raw_relative'] = max(diagnostics[label + '_raw_relative'], float(residual.max()) / scale)
        diagnostics[label + '_roundoff_relative'] = max(diagnostics[label + '_roundoff_relative'], float(propagated.max()) / scale)
    diagnostics['joint_method'] = ('Knot translation from original DAT; shared rotation and uniform dilation; '
        'clamps permit dilation only; residual projection propagates componentwise FRD E12.5 / DAT E13.6 intervals. '
        'Same-director/thickness groups must share native expanded node IDs. Rotation gate includes its rounding upper bound.')
    return checks, diagnostics
