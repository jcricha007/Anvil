"""Picking and field association preserve actual quadratic element/face IDs."""

import numpy as np
import pytest
from test_solids import case, native_fields
from anvil.solid_scene import (
    exterior_faces,
    surface_grid,
    region_surface,
    picked_region,
)
from anvil.solid_results import solid_result


def test_exterior_quadratic_faces_and_region_pick(case):
    pytest.importorskip("pyvista")
    surface = surface_grid(case.mesh)
    assert surface.n_cells == 16
    assert len(exterior_faces(case.mesh)) == 4
    for face in range(1, 5):
        name = picked_region(case.mesh, 0, face)
        assert name == f"face_{face}"
        selected = region_surface(surface, case.mesh, name)
        assert selected.n_cells == 4
        assert set(selected["solid_face_number"]) == {face}
    assert picked_region(case.mesh, 999, 1) is None


def test_surface_displacement_and_unaveraged_gauss_peak_binding(case):
    pytest.importorskip("pyvista")
    r = solid_result(case, native_fields(case))
    surface = surface_grid(case.mesh, r, scale=200)
    np.testing.assert_allclose(
        surface.points, np.array(case.mesh.nodes) + 200 * np.array(r["displacement_m"])
    )
    np.testing.assert_allclose(
        surface["ip_peak_von_mises_pa"], max(r["ip_von_mises_pa"][0])
    )
    np.testing.assert_allclose(
        surface["nodal_syz_pa"], np.array(r["nodal_stress_pa"])[:, 4]
    )
