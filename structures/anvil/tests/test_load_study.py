"""Check consistent C3D10 forces and the aircraft-frame sign conventions."""
import numpy as np
import pytest

from anvil.load_study import add_static_loading, mass_weights
from anvil.solids import applied_forces
from test_solids import case


def test_acceleration_preserves_force_moment_and_existing_loads(case):
    nodes = np.asarray(case.mesh.nodes)
    conn = np.array(case.mesh.tetrahedra)[:, :4]
    corners = nodes[conn]
    mass = np.linalg.det(corners[:, 1:] - corners[:, :1]) * 2700 / 6
    center = np.average(corners.mean(axis=1), axis=0, weights=mass)
    original = applied_forces(case)
    gravity, total = add_static_loading(case, "Gravity", [0, 0, -9.80665], density=2700)
    delta = applied_forces(gravity) - original
    np.testing.assert_allclose(total, [0, 0, -9.80665 * sum(mass)])
    np.testing.assert_allclose(delta.sum(axis=0), total)
    np.testing.assert_allclose(np.cross(nodes, delta).sum(axis=0), np.cross(center, total))
    restored, _ = add_static_loading(gravity, "Frame acceleration", [0, 0, -9.80665], density=2700)
    np.testing.assert_allclose(applied_forces(restored), original, atol=1e-10)
    np.testing.assert_array_equal(applied_forces(case), original)


def test_concentrated_force_and_invalid_inputs(case):
    result, _ = add_static_loading(case, "Point force", [12, 0, -3], node=2)
    difference = applied_forces(result) - applied_forces(case)
    assert difference[2].tolist() == [12, 0, -3]
    assert np.count_nonzero(difference) == 2
    with pytest.raises(ValueError):
        add_static_loading(case, "Point force", [0, 1, 0], node=len(case.mesh.nodes))
    with pytest.raises(ValueError):
        add_static_loading(case, "Gravity", [0, 1, 0], density=-3)
    with pytest.raises(ValueError):
        add_static_loading(case, "Frame acceleration", [0, np.nan, 0], density=1)


def test_curved_tetrahedron_consistent_mass(case):
    # Move an edge midpoint along its edge. The physical volume is unchanged.
    mesh = case.mesh.model_copy(deep=True)
    a, b, _, _, mid = mesh.tetrahedra[0][:5]
    x = np.array(mesh.nodes)
    mesh.nodes[mid] = tuple(0.53*x[a] + 0.47*x[b])
    curved = mass_weights(mesh, 10)
    original = mass_weights(case.mesh, 10)
    np.testing.assert_allclose(curved.sum(), original.sum())
    np.testing.assert_allclose(curved @ np.array(mesh.nodes), original @ x)
    assert not np.allclose(curved, original)
