import threading
from pathlib import Path
import numpy as np
import pytest
from anvil.eigen_archives import read_eigen_run
from anvil.modal_tracking import (
    interpolate_modes,
    subspace_correlation,
    frequency_clusters,
    assign_clusters,
)
from anvil.models import CaseError
from test_modal_participation import DenseMetric

pytest.importorskip("scipy")


def fixture_mesh():
    return read_eigen_run(Path(__file__).parent / "fixtures/eigen_native/modal")[
        "case"
    ].mesh


def polynomial(x):
    return np.column_stack(
        (1 + 2 * x[:, 0] + 3 * x[:, 1] ** 2, x[:, 0] * x[:, 2] - 0.3, 2 * x[:, 2] ** 2)
    )


def test_quadratic_interpolation_between_unrelated_node_locations_and_order():
    mesh = fixture_mesh()
    corners = np.asarray(mesh.nodes)[np.asarray(mesh.tetrahedra)[:, :4]]
    points = np.einsum("eij,i->ej", corners, [0.1, 0.2, 0.3, 0.4])[::-1]
    vectors = polynomial(np.asarray(mesh.nodes))[:, :, None]
    result = interpolate_modes(mesh, vectors, points)
    np.testing.assert_allclose(result[:, :, 0], polynomial(points), atol=2e-14)
    # A node permutation changes neither the geometry nor the interpolated field.
    perm = np.random.default_rng(7).permutation(len(mesh.nodes))
    reverse = np.argsort(perm)
    data = mesh.model_dump()
    data.update(
        nodes=np.asarray(mesh.nodes)[perm].tolist(),
        tetrahedra=reverse[np.asarray(mesh.tetrahedra)].tolist(),
    )
    remapped = type(mesh).model_validate(data)
    np.testing.assert_allclose(
        interpolate_modes(remapped, vectors[perm], points), result, atol=2e-14
    )


def test_no_extrapolation_curved_mapping_or_cancelled_interpolation():
    mesh = fixture_mesh()
    values = polynomial(np.asarray(mesh.nodes))[:, :, None]
    with pytest.raises(CaseError, match="outside"):
        interpolate_modes(mesh, values, [[3, 0, 0]])
    event = threading.Event()
    event.set()
    with pytest.raises(CaseError, match="cancelled"):
        interpolate_modes(mesh, values, mesh.nodes, cancel_event=event)
    mesh = mesh.model_copy(deep=True)
    node = mesh.tetrahedra[0][4]
    xyz = list(mesh.nodes[node])
    xyz[0] += 0.001
    mesh.nodes[node] = tuple(xyz)
    with pytest.raises(CaseError, match="straight-sided"):
        interpolate_modes(mesh, values, mesh.nodes)


def test_repeated_eigenspace_is_invariant_under_rotation_sign_and_scale():
    matrix = DenseMetric(np.diag([1.0, 3.0, 5.0, 7.0]))
    left = np.array([[1.0, 0.0], [0.0, 1.0], [0.0, 0.0], [0.0, 0.0]])
    theta = 0.71
    rotation = np.array(
        [[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]]
    )
    right = left @ rotation @ np.diag([-2.0, 5.0])
    assert subspace_correlation(left, right, matrix)[
        "minimum_correlation"
    ] == pytest.approx(1.0, abs=1e-14)
    assert (
        subspace_correlation(left[:, :1], right[:, :1], matrix)["minimum_correlation"]
        < 0.9
    )
    other = np.eye(4)[:, 2:]
    assert subspace_correlation(left, other, matrix)["minimum_correlation"] == 0
    with pytest.raises(CaseError, match="dependent"):
        subspace_correlation(np.ones((4, 2)), right, matrix)


def test_global_assignment_handles_swaps_and_detects_ambiguous_alternatives():
    assignment, margin = assign_clusters([[0.1, 0.99, 0.02], [0.98, 0.05, 0.1]])
    assert assignment == [1, 0] and margin > 0.8
    assignment, margin = assign_clusters([[0.99, 0.99], [0.99, 0.99]])
    assert assignment is not None and margin == 0
    assert assign_clusters([[-1, -1]]) == (None, 0.0)
    assert assign_clusters([[1], [1]]) == (None, 0.0)
    # Greedy row-by-row assignment would pick the wrong solution here.
    assert assign_clusters([[0.9, 0.89], [0.88, 0.1]])[0] == [1, 0]


def test_cluster_band_requires_an_observed_upper_neighbour():
    groups = frequency_clusters([100, 100.5, 400, 600, 600.01], 0.02)
    assert groups == [[0, 1], [2], [3, 4]]
    assert [g for g in groups[:-1] if g[0] < 2] == [[0, 1]]
    with pytest.raises(CaseError):
        frequency_clusters([2, 1], 0.02)
