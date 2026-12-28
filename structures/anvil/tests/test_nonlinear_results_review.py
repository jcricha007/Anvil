"""Independent affine geometry oracle, native field binding, and optional VTK data."""

import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from anvil.models import CaseError
from anvil.nonlinear_review import NonlinearReview
from anvil.nonlinear_scene import spatial_data, scene_meshes

FIXTURES = Path(__file__).parent / "fixtures/nonlinear_native"


def affine_example():
    corners = np.array([[0., 0, 0], [2., 0, 0], [0, 3., 0], [0, 0, 4.]])
    edges = [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)]
    nodes = np.vstack([corners, [(corners[i] + corners[j]) / 2 for i, j in edges]])
    # A curved mid-edge also checks quadratic interpolation, not a corner-only map.
    nodes[4] += [0.01, 0.02, 0.03]
    transform = np.array([[1.2, 0.15, 0.1], [0, 0.85, 0], [0.2, 0, 1.1]])
    translation = np.array([0.2, -0.1, 0.3])
    u = nodes @ (transform - np.eye(3)).T + translation
    case = SimpleNamespace(mesh=SimpleNamespace(nodes=nodes, tetrahedra=[list(range(10))]))
    frame = dict(increment=1, load_factor=0.5, displacement_m=u,
                 ip_stress_pa=np.arange(24).reshape(1, 4, 6),
                 ip_von_mises_pa=[[2, 4, 6, 8]], ip_equivalent_plastic_strain=[[0, .01, .02, .03]])
    return case, frame, transform, translation


@pytest.mark.parametrize("scale", [0, 1, 7.5])
def test_quadratic_geometry_and_physical_jacobian_independent_of_visual_scale(scale):
    case, frame, transform, translation = affine_example()
    data = spatial_data(case, frame, scale)
    # Independent four-point tetrahedron quadrature and explicit C3D10 polynomials.
    a, b = (5 + 3 * np.sqrt(5)) / 20, (5 - np.sqrt(5)) / 20
    barycentric = np.full((4, 4), b)
    np.fill_diagonal(barycentric, a)
    expected = []
    for l in barycentric:
        weights = [*(l * (2 * l - 1)), 4*l[0]*l[1], 4*l[1]*l[2], 4*l[2]*l[0],
                   4*l[0]*l[3], 4*l[1]*l[3], 4*l[2]*l[3]]
        expected.append(np.array(weights) @ case.mesh.nodes)
    expected = np.array(expected)[None, :, :]
    displacement = expected @ (transform - np.eye(3)).T + translation
    np.testing.assert_allclose(data["ip_reference_m"], expected)
    np.testing.assert_allclose(data["ip_displacement_m"], displacement)
    np.testing.assert_allclose(data["ip_display_m"], expected + scale * displacement)
    np.testing.assert_allclose(data["ip_deformation_jacobian"], np.linalg.det(transform))
    np.testing.assert_allclose(data["node_display_m"], case.mesh.nodes + scale * frame["displacement_m"])
    np.testing.assert_array_equal(data["ip_stress_pa"], frame["ip_stress_pa"])


@pytest.mark.parametrize("scale", [-1, 1e6 + 1, float("nan"), float("inf"), True, "1", None])
def test_invalid_display_scale_refused(scale):
    case, frame, _, _ = affine_example()
    with pytest.raises(CaseError, match="display scale"):
        spatial_data(case, frame, scale)


@pytest.fixture
def review():
    pytest.importorskip("pyccx")
    return NonlinearReview(FIXTURES / "plastic")


def test_native_increment_fields_and_history_are_exact_copies(review):
    expected = json.loads((FIXTURES / "plastic/result.json").read_text())
    request = json.loads((FIXTURES / "plastic/request.json").read_text())
    node = review.default_history_node
    # Fixture uses one named-face total force, independently inspect the request.
    assert not request["case"]["forces"]
    total = np.array([s["total_force_n"] for s in request["case"]["surface_loads"]]).sum(axis=0)
    rows = review.response_history(node)
    assert [r["increment"] for r in rows] == [1, 2]
    for row, frame in zip(rows, expected["frames"]):
        np.testing.assert_allclose([row[f"u{axis}_m"] for axis in "xyz"], frame["displacement_m"][node])
        np.testing.assert_allclose([row[f"applied_f{axis}_n"] for axis in "xyz"], total * frame["load_factor"])
        data = review.spatial_data(row["increment"], 5)
        for key in ["displacement_m", "ip_stress_pa", "ip_von_mises_pa", "ip_equivalent_plastic_strain"]:
            np.testing.assert_array_equal(data[key], frame[key])
            data[key][:] = 999
            np.testing.assert_array_equal(review.spatial_data(row["increment"])[key], frame[key])
        assert data["ip_deformation_jacobian"].min() == pytest.approx(frame["minimum_deformation_jacobian"])
    rows[0]["ux_m"] = 999
    assert review.response_history(node)[0]["ux_m"] != 999
    with pytest.raises(CaseError, match="accepted increment"):
        review.spatial_data(0)


@pytest.mark.parametrize("node", [-1, 100000, 1.0, True, "1", None])
def test_invalid_probe_node_refused(review, node):
    with pytest.raises(CaseError, match="zero-based"):
        review.response_history(node)


def test_vtk_samples_preserve_element_gauss_identity_and_no_stress_smoothing(review):
    pytest.importorskip("pyvista")
    data = review.spatial_data(1, 8)
    grid, samples = scene_meshes(data)
    assert grid.n_points == review.node_count
    assert samples.n_points == 4 * review.element_count
    np.testing.assert_allclose(grid.points, data["node_reference_m"] + 8 * data["displacement_m"])
    np.testing.assert_allclose(samples.points, data["ip_display_m"].reshape(-1, 3))
    for e in range(review.element_count):
        for q in range(4):
            i = 4 * e + q
            assert samples["element_zero_based"][i] == e
            assert samples["gauss_point_one_based"][i] == q + 1
            assert samples["ip_von_mises_pa"][i] == data["ip_von_mises_pa"][e, q]
            assert samples["ip_equivalent_plastic_strain"][i] == data["ip_equivalent_plastic_strain"][e, q]
    assert grid.field_data["increment"][0] == samples.field_data["increment"][0] == 1
    assert not any("stress" in key or "mises" in key for key in grid.point_data.keys())
    np.testing.assert_allclose(grid.cell_data["minimum_ip_det_F"], data["ip_deformation_jacobian"].min(axis=1))


def test_constant_zero_component_and_negative_displacement_history(review):
    support = review._case.supports[0]
    component = "xyz"[support.dofs[0] - 1]
    for row in review.response_history(support.node):
        assert row[f"u{component}_m"] == 0
    negative = next(i for i, u in enumerate(review._result["frames"][-1]["displacement_m"]) if min(u) < 0)
    row = review.response_history(negative)[-1]
    assert min(row[f"u{axis}_m"] for axis in "xyz") < 0
