"""Rigid-knot replay must reject hinges and weakened rotational supports."""
import os
from pathlib import Path

import numpy as np
import pytest

from anvil.airframe_shell_models import AirframeShellCase, airframe_shell_case, expanded_geometry, element_patches
from anvil.airframe_shell_joint_checks import joint_checks
from anvil.models import SolveError
from anvil.shell_native import read_shell_native


MAPPING = [0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 6, 7, 4, 5, 6, 7, 0, 1, 2, 3]
LEVELS = [-1] * 4 + [1] * 4 + [-1] * 4 + [1] * 4 + [0] * 4


def motion_fixture(rotation=(.001, -.002, .0007), translation=(.00012, -.00024, .00035)):
    case = airframe_shell_case(configuration='skin_rib_spar', nx=2, ny=2, nz=1)
    expected = expanded_geometry(case)
    ids, coordinates, owners, cells = {}, [], [], []
    for row, directors, xyz, patch in zip(case.quads, case.directors, expected, element_patches(case)):
        cell = []
        for local, level, coordinate in zip(MAPPING, LEVELS, xyz):
            owner = row[local]
            key = owner, tuple(directors[local]), patch.thickness_m, level
            if key not in ids:
                ids[key] = len(coordinates)
                coordinates.append(coordinate)
                owners.append(owner)
            cell.append(ids[key])
        cells.append(cell)
    coordinates, owners = np.array(coordinates), np.array(owners)
    u = np.tile(translation, (len(case.nodes), 1))
    u[case.clamped_nodes] = 0
    omega = np.tile(rotation, (len(case.nodes), 1))
    omega[case.clamped_nodes] = 0
    arms = coordinates - np.asarray(case.nodes)[owners]
    displacement = u[owners] + np.cross(omega[owners], arms) + .0003 * arms
    native = dict(elements=np.array(cells), DISP=displacement, u=u)
    return case, native, coordinates, owners


def node_children(case, owners, *, fixed=False):
    joints = set(n for joint in case.joints for n in joint.nodes)
    candidates = set(case.clamped_nodes) if fixed else joints - set(case.clamped_nodes)
    node = next(node for node in sorted(candidates) if np.count_nonzero(owners == node) >= 4)
    return node, np.flatnonzero(owners == node)


def test_exact_shared_knot_and_clamped_dilation():
    case, native, xyz, owners = motion_fixture()
    checks, diagnostics = joint_checks(case, native, xyz, owners)
    assert checks['joint_kinematic_relative'] < 1e-10
    assert checks['clamped_rotation_relative'] < 1e-10
    assert .002 < checks['maximum_joint_rotation_rad'] < .003
    assert diagnostics['checked_joint_nodes'] == len({n for j in case.joints for n in j.nodes})
    assert diagnostics['checked_clamped_nodes'] == len(case.clamped_nodes)


def test_hinged_rotation_preserving_original_translation_is_rejected():
    case, native, xyz, owners = motion_fixture()
    node, children = node_children(case, owners)
    # Rotate just one director family about the original node. Its thickness
    # mean and the original DAT translation are unchanged, but the joint hinges.
    chosen = next((e, row.index(node)) for e, row in enumerate(case.quads) if node in row)
    element, local = chosen
    positions = [local, local + 4, local + 16] if local < 4 else [local + 4, local + 8]
    ids = native['elements'][element, positions]
    arms = xyz[ids] - np.asarray(case.nodes[node])
    native['DISP'][ids] += np.cross((.003, .002, -.001), arms)
    checks, _ = joint_checks(case, native, xyz, owners)
    assert checks['joint_kinematic_relative'] > .01


def test_fully_clamped_rotation_cannot_hide_behind_zero_mean_translation():
    case, native, xyz, owners = motion_fixture()
    node, children = node_children(case, owners, fixed=True)
    arms = xyz[children] - np.asarray(case.nodes[node])
    native['DISP'][children] += np.cross((.003, .002, -.001), arms)
    assert np.array_equal(native['u'][node], (0, 0, 0))
    checks, _ = joint_checks(case, native, xyz, owners)
    assert checks['clamped_rotation_relative'] > .1


def test_single_director_clamp_also_binds_rotation():
    case, native, xyz, owners = motion_fixture()
    node = next(n for n in case.clamped_nodes if np.count_nonzero(owners == n) == 3)
    ids = np.flatnonzero(owners == node)
    native['DISP'][ids] += np.cross((.002, .001, 0), xyz[ids] - case.nodes[node])
    checks, _ = joint_checks(case, native, xyz, owners)
    assert checks['clamped_rotation_relative'] > .1


def test_large_joint_rotation_fails_the_small_rotation_scope_gate():
    case, native, xyz, owners = motion_fixture(rotation=(.02, 0, 0))
    checks, _ = joint_checks(case, native, xyz, owners)
    assert checks['joint_kinematic_relative'] < 1e-10
    assert checks['maximum_joint_rotation_rad'] > .01


def test_print_roundoff_is_projected_without_relaxing_the_residual_gate():
    case, native, xyz, owners = motion_fixture(rotation=(.001123456, -.002365117, .000754345),
                                               translation=(.00012345678, -.00025351672, .00039721119))
    native['DISP'] = np.vectorize(lambda x: float(f'{x:.5e}'))(native['DISP'])
    native['u'] = np.vectorize(lambda x: float(f'{x:.6e}'))(native['u'])
    checks, diagnostics = joint_checks(case, native, xyz, owners)
    assert diagnostics['joint_kinematic_raw_relative'] > 0
    assert checks['joint_kinematic_relative'] < 2e-4
    assert checks['clamped_rotation_relative'] < 2e-4


def test_duplicated_coincident_smooth_nodes_do_not_count_as_connected():
    case, native, xyz, owners = motion_fixture()
    # Duplicate a shared expanded node in exactly one neighboring element.
    counts = np.bincount(native['elements'].ravel())
    ident = int(np.flatnonzero(counts > 1)[0])
    element, local = np.argwhere(native['elements'] == ident)[-1]
    replacement = len(xyz)
    native['elements'][element, local] = replacement
    native['DISP'] = np.vstack((native['DISP'], native['DISP'][ident]))
    xyz = np.vstack((xyz, xyz[ident]))
    owners = np.append(owners, owners[ident])
    with pytest.raises(SolveError, match='do not share'):
        joint_checks(case, native, xyz, owners)


def test_distinct_knot_groups_cannot_alias_a_center_node():
    case, native, xyz, owners = motion_fixture()
    node = next(n for n in {n for j in case.joints for n in j.nodes}
                if np.count_nonzero(owners == n) >= 6)
    positions = [(e, row.index(node) + 16) for e, row in enumerate(case.quads) if node in row[:4]]
    first = native['elements'][positions[0]]
    target = next(position for position in positions if native['elements'][position] != first)
    native['elements'][target] = first
    with pytest.raises(SolveError, match='alias|do not share'):
        joint_checks(case, native, xyz, owners)


def test_cancellation_is_checked_before_any_joint_work():
    case, native, xyz, owners = motion_fixture()
    def stop():
        raise InterruptedError('test cancellation')
    with pytest.raises(InterruptedError, match='cancellation'):
        joint_checks(case, native, xyz, owners, checkpoint=stop)


@pytest.mark.skipif(not os.environ.get('ANVIL_AIRFRAME_NATIVE_ARCHIVE'), reason='A retained native run is optional.')
def test_retained_native_rigid_joint_and_clamped_rotation():
    root = Path(os.environ['ANVIL_AIRFRAME_NATIVE_ARCHIVE'])
    case = AirframeShellCase.model_validate_json((root / 'request.json').read_bytes())
    native = read_shell_native(case, root / 'native')
    exact = np.empty_like(native['coordinates'])
    owners = np.full(len(exact), -1, int)
    for row, cell, coordinates in zip(case.quads, native['elements'], expanded_geometry(case)):
        exact[cell] = coordinates
        owners[cell] = np.asarray(row)[MAPPING]
    checks, diagnostics = joint_checks(case, native, exact, owners)
    assert checks['joint_kinematic_relative'] <= 2e-4
    assert checks['clamped_rotation_relative'] <= 2e-4
    assert checks['maximum_joint_rotation_rad'] <= .01
    assert diagnostics['checked_joint_nodes'] > 0
