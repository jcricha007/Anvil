"""Raw component values, geometry picking and solver-free saved-run inspection."""
import json
import sys

import numpy as np
import pytest
from pydantic import ValidationError

from anvil.archives import read_run
from anvil.cases import rectangular_case
from anvil.cli import main
from anvil.inspection import ELEMENT_COMPONENT_FIELDS, locate_element, probe_element
from anvil.io import export_run
from anvil.models import CaseError
from anvil.service import solve_case


@pytest.fixture
def solved():
    pytest.importorskip('solidspy')
    case = rectangular_case(nx=3, ny=2, mode='tension', force_n=1000)
    return case, solve_case(case)


def test_exact_tension_probe_preserves_global_fields_and_reference_geometry(solved):
    case, result = solved
    value = probe_element(case, result, 0)
    sigma = 1000/(.1*case.thickness_m)
    epsilon = sigma/case.material.young_modulus_pa
    assert value.stress_xx_pa == pytest.approx(sigma, rel=1e-10)
    assert value.strain_xx == pytest.approx(epsilon, rel=1e-10)
    assert value.strain_yy == pytest.approx(-case.material.poisson_ratio*epsilon, rel=1e-10)
    assert value.node_ids == case.triangles[0]
    np.testing.assert_allclose(value.centroid_m, np.asarray(case.nodes)[list(value.node_ids)].mean(axis=0))
    assert value.area_m2 == pytest.approx(.5/3*.1/2/2)
    assert value.backend == 'solidspy'
    assert value.stress_xx_pa == result.element_stress_pa[0][0]


def test_exact_shear_probe_keeps_engineering_gamma_not_tensor_half():
    pytest.importorskip('solidspy')
    from test_mystran_element_acceptance import pure_shear_case
    case, gamma, tau = pure_shear_case()
    result = solve_case(case)
    probe = probe_element(case, result, 0)
    assert probe.engineering_shear_xy == pytest.approx(gamma, rel=1e-12)
    assert probe.shear_xy_pa == pytest.approx(tau, rel=1e-12)
    assert probe.von_mises_pa == pytest.approx(np.sqrt(3)*tau, rel=1e-12)


def test_centroids_shared_edges_and_outside_points_have_deterministic_ids(solved):
    case, result = solved
    xy = np.asarray(case.nodes)
    for i, tri in enumerate(case.triangles):
        assert locate_element(case, xy[list(tri)].mean(axis=0)) == i
    shared = sorted(set(case.triangles[0]) & set(case.triangles[1]))
    assert locate_element(case, xy[shared].mean(axis=0)) == 0
    assert locate_element(case, (-1, -1)) is None
    assert locate_element(case, case.nodes[0]) == 0


def test_picking_uses_the_displayed_deformation_and_handles_folds(solved):
    case, result = solved
    xy, tri = np.asarray(case.nodes), case.triangles[0]
    view = xy + 100*np.asarray(result.displacement_m)
    assert locate_element(case, view[list(tri)].mean(axis=0), result=result, deformation_scale=100) == 0
    # Synthetic reflected/collapsed views test selection geometry only, not FEM.
    reflected = result.model_copy(deep=True)
    reflected.displacement_m = [(0, -2*y) for x, y in case.nodes]
    point = xy[list(tri)].mean(axis=0)*[1, -1]
    assert locate_element(case, point, result=reflected, deformation_scale=1) == 0
    reflected.displacement_m = [(0, -y) for x, y in case.nodes]
    assert locate_element(case, (0.1, 0), result=reflected, deformation_scale=1) is None


@pytest.mark.parametrize('element', [-1, True, 999, 1.5])
def test_invalid_element_ids_are_rejected(solved, element):
    with pytest.raises(CaseError, match='Element ID'):
        probe_element(*solved, element)


@pytest.mark.parametrize('point', [(np.nan, 0), (0, np.inf), (0, 1, 2)])
def test_bad_probe_points_are_rejected(solved, point):
    with pytest.raises(CaseError):
        locate_element(solved[0], point)


def test_probe_revalidates_mutable_data_and_case_digest(solved):
    case, result = solved
    result.element_strain[0] = (np.nan, 0, 0)
    with pytest.raises(ValidationError):
        probe_element(case, result, 0)
    result.element_strain[0] = (0, 0, 0)
    result.element_stress_pa.pop()
    with pytest.raises(CaseError, match='array lengths'):
        probe_element(case, result, 0)
    case.name = 'Edited'
    with pytest.raises(CaseError, match='different case'):
        locate_element(case, (0, 0), result=result)


@pytest.mark.parametrize('field', list(ELEMENT_COMPONENT_FIELDS))
def test_component_contours_use_flat_raw_values_correct_units_and_signed_scale(solved, field):
    pytest.importorskip('matplotlib')
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from anvil.plotting import draw_case
    case, result = solved
    figure = Figure()
    FigureCanvasAgg(figure)
    ax = draw_case(figure, case, result, field=field, selected_element=1)
    attribute, component, factor, label = ELEMENT_COMPONENT_FIELDS[field]
    expected = np.asarray(getattr(result, attribute))[:, component]*factor
    artist = ax.collections[0]
    np.testing.assert_array_equal(artist.get_array(), expected)
    assert artist.get_cmap().name == 'coolwarm'
    assert artist.norm.vmin == -artist.norm.vmax
    assert figure.axes[1].get_ylabel() == label
    assert any(line.get_label() == 'Element 1' for line in ax.lines)
    figure.canvas.draw()


def test_cli_probe_is_solver_free_and_preserves_native_provenance(monkeypatch, tmp_path, capsys):
    from anvil.backends.mystran import MystranBackend
    from test_mystran_backend import synthetic_native
    case = rectangular_case(nx=1, ny=1, mode='tension', force_n=1000)
    synthetic_native(monkeypatch, case)
    result = solve_case(case, backend=MystranBackend(sys.executable, diagnostics_root=tmp_path/'native'))
    folder = export_run(case, result, tmp_path/'runs')
    def forbidden(*args, **kwargs):
        raise AssertionError('Inspection must not solve or launch a native process')
    monkeypatch.setattr('anvil.cli.solve_case', forbidden)
    monkeypatch.setattr('anvil.mystran_native._execute', forbidden)
    assert main(['probe-run', str(folder), '--element', '1']) == 0
    value = json.loads(capsys.readouterr().out)
    assert value['backend'] == 'mystran' and value['element_id'] == 1
    assert value['engineering_shear_xy'] == result.element_strain[1][2]
    assert value['strain_convention'] == 'engineering_gamma_xy'
    assert main(['probe-run', str(folder), '--element', '-1']) == 2


def test_probe_rejects_unavailable_result_and_bad_display_scale(solved):
    case, result = solved
    with pytest.raises(CaseError, match='solved result'):
        probe_element(case, None, 0)
    with pytest.raises(CaseError, match='matching result'):
        locate_element(case, (0, 0), deformation_scale=1)
    for scale in (-1, np.inf):
        with pytest.raises(CaseError, match='scale'):
            locate_element(case, (0, 0), result=result, deformation_scale=scale)


def test_zero_component_contour_has_a_finite_symmetric_color_scale(solved):
    pytest.importorskip('matplotlib')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from anvil.plotting import draw_case
    case, result = solved
    result.element_strain = [(0, 0, 0)]*len(case.triangles)
    figure = Figure()
    FigureCanvasAgg(figure)
    ax = draw_case(figure, case, result, field='Engineering shear strain XY')
    artist = ax.collections[0]
    assert np.isfinite([artist.norm.vmin, artist.norm.vmax]).all()
    assert artist.norm.vmin < 0 < artist.norm.vmax
    np.testing.assert_array_equal(artist.get_array(), 0)
    figure.canvas.draw()
