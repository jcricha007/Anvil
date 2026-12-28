"""Independent laminate section benchmarks, identity and desktop draft contracts."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pytest

from anvil.composite_laminates import (PlyMaterial, LaminateRequest, LaminatePly,
    analyze_laminate, laminate_stiffness, example_laminate, from_coreweave_candidate)
from anvil.composite_laminate_archives import (save_laminate_run, read_laminate_run,
    read_laminate_request, export_laminate_csv)
from anvil.composite_laminate_documents import (document_from_request, request_from_document,
                                              validate_laminate_document)


def request(angles=(0,), thickness=.001, **material):
    card = dict(name='Reference ply', source='Analytical benchmark', e1_pa=135e9,
                e2_pa=10e9, g12_pa=5e9, nu12=.3, density_kg_m3=1600)
    card.update(material)
    return LaminateRequest(materials={'p': card},
        plies=[dict(material='p', angle_deg=angle, thickness_m=thickness) for angle in angles])


def test_isotropic_membrane_and_bending_closed_form():
    young, nu, h = 70e9, .3, .002
    model = request((0,), h, e1_pa=young, e2_pa=young, g12_pa=young/(2*(1+nu)), nu12=nu)
    model.membrane_n_per_m = (1000., -400., 200.)
    model.moment_n = (.5, .2, -.1)
    result = analyze_laminate(model)
    compliance = np.array([[1, -nu, 0], [-nu, 1, 0], [0, 0, 2*(1+nu)]])/young
    q = np.linalg.inv(compliance)
    np.testing.assert_allclose(result['a_n_per_m'], q*h, rtol=1e-14)
    np.testing.assert_allclose(result['b_n'], 0, atol=1e-12)
    np.testing.assert_allclose(result['d_n_m'], q*h**3/12, rtol=1e-14)
    np.testing.assert_allclose(result['midplane_strain'], compliance @ model.membrane_n_per_m/h)
    np.testing.assert_allclose(result['curvature_per_m'], 12*compliance @ model.moment_n/h**3)
    for face in result['plies'][0]['faces']:
        expected = np.array(model.membrane_n_per_m)/h+12*face['z_m']*np.array(model.moment_n)/h**3
        np.testing.assert_allclose(face['stress_xy_pa'], expected)
    assert result['areal_mass_kg_m2'] == pytest.approx(3.2)
    assert max(result['checks'].values()) < 1e-12


def test_off_axis_single_ply_tensor_stress_and_published_modulus():
    # Roylance, MIT OCW Example 1: Kevlar/epoxy at 30 deg; Ex=11.33 GPa
    # (published to four significant figures). Stress transformation here is
    # independently evaluated as tensor components, not via production T.
    model = request((30,), e1_pa=82e9, e2_pa=4e9, g12_pa=2.8e9, nu12=.25)
    model.membrane_n_per_m = (1000, 0, 0)
    result = analyze_laminate(model)
    m, n, sigma = np.sqrt(3)/2, .5, 1e6
    expected_stress = [m*m*sigma, n*n*sigma, -m*n*sigma]
    for face in result['plies'][0]['faces']:
        np.testing.assert_allclose(face['stress_12_pa'], expected_stress, rtol=1e-13)
        np.testing.assert_allclose(face['stress_xy_pa'], [sigma, 0, 0], atol=1e-8)
    effective = sigma/result['midplane_strain'][0]
    # The text prints four significant figures at intermediate steps too.
    assert effective == pytest.approx(11.33e9, rel=1e-3)


def test_mit_unsymmetric_crossply_published_abd():
    # Roylance Example 2 (p.11): source has total thickness 1. Scale length
    # by 1e-3, hence A*1e-3, B*1e-6 and D*1e-9. Ignore published roundoff
    # in theoretical zero entries caused by single-precision pi in that code.
    model = request((0, 90), .0005, e1_pa=230e9, e2_pa=6.6e9, g12_pa=4.8e9, nu12=.25)
    a, b, d, _ = laminate_stiffness(model)
    np.testing.assert_allclose(a, [[118.5e6, 1.653e6, 0], [1.653e6, 118.5e6, 0], [0, 0, 4.8e6]], rtol=5e-4, atol=1e-7)
    np.testing.assert_allclose(b, [[-27980, 0, 0], [0, 27980, 0], [0, 0, 0]], rtol=5e-4, atol=1e-8)
    np.testing.assert_allclose(d, [[9.876, .1377, 0], [.1377, 9.876, 0], [0, 0, .4]], rtol=5e-4, atol=1e-10)
    model.membrane_n_per_m = (1000, 0, 0)
    result = analyze_laminate(model)
    assert result['curvature_per_m'][0] > 0
    assert result['midplane_strain'][0] == pytest.approx(2.548e-5, rel=5e-4)


def test_symmetric_balanced_stack_and_reversal():
    model = example_laminate()
    a, b, _, _ = laminate_stiffness(model)
    assert np.max(abs(b)) < 1e-11
    assert abs(a[0, 2]) < 1e-8 and abs(a[1, 2]) < 1e-8
    asymmetric = request((0, 30, 90))
    asymmetric.membrane_n_per_m = (1000, 200, -50)
    original = analyze_laminate(asymmetric)
    asymmetric.plies.reverse()
    reverse = analyze_laminate(asymmetric)
    np.testing.assert_allclose(reverse['midplane_strain'], original['midplane_strain'])
    np.testing.assert_allclose(reverse['curvature_per_m'], -np.array(original['curvature_per_m']))
    np.testing.assert_allclose(reverse['b_n'], -np.array(original['b_n']), atol=1e-8)


def test_thickness_scaling_and_zero_load():
    thin = request((0, 45, 90), .0001)
    thick = request((0, 45, 90), .01)
    r0, r1 = analyze_laminate(thin), analyze_laminate(thick)
    assert r0['scaled_condition_number'] == pytest.approx(r1['scaled_condition_number'])
    assert r0['strain_energy_j_per_m2'] == 0
    assert r0['checks'] == {'resultant_relative': 0., 'energy_work_relative': 0.}


@pytest.mark.parametrize('field,value', [('e1_pa', 0), ('e2_pa', float('nan')), ('g12_pa', -1), ('nu12', 10)])
def test_unstable_or_nonfinite_material_refused(field, value):
    with pytest.raises(ValueError): request(**{field: value})


def test_missing_material_and_large_stack_refused():
    model = example_laminate().model_dump(mode='json')
    model['plies'][0]['material'] = 'absent'
    with pytest.raises(ValueError): LaminateRequest.model_validate(model)
    model = example_laminate().model_dump(mode='json'); model['plies'] *= 33
    with pytest.raises(ValueError): LaminateRequest.model_validate(model)


def test_ill_conditioned_material_and_cancel():
    model = request(e1_pa=1e-8, e2_pa=1e-8, g12_pa=1e14, nu12=0)
    with pytest.raises(ValueError, match='ill-conditioned'): analyze_laminate(model)
    def stop(): raise InterruptedError('cancel')
    with pytest.raises(InterruptedError): analyze_laminate(example_laminate(), checkpoint=stop)


def test_checked_archive_reopens_and_exports(tmp_path):
    model = example_laminate()
    folder = save_laminate_run(model, tmp_path)
    loaded = read_laminate_run(folder)
    assert loaded['request'] == model
    assert loaded['report']['native_solver_executed'] is False
    assert loaded['result']['passed']
    out = export_laminate_csv(folder, tmp_path/'plies.csv')
    assert len(out.read_text().splitlines()) == 17


@pytest.mark.parametrize('rehashed', [False, True])
def test_result_tamper_refused_even_when_hashes_updated(tmp_path, rehashed):
    folder = save_laminate_run(example_laminate(), tmp_path)
    result = json.loads((folder/'result.json').read_text())
    result['plies'][0]['faces'][0]['stress_12_pa'][0] *= 2
    raw = json.dumps(result).encode(); (folder/'result.json').write_bytes(raw)
    if rehashed:
        report = json.loads((folder/'run.json').read_text())
        report['files']['result.json'] = sha256(raw).hexdigest()
        (folder/'run.json').write_text(json.dumps(report))
    with pytest.raises(ValueError): read_laminate_run(folder)


def test_cancel_before_archive_completion(tmp_path):
    def stop():
        if list(tmp_path.glob('*/run.pending.json')): raise InterruptedError('cancel')
    with pytest.raises(InterruptedError): save_laminate_run(example_laminate(), tmp_path, checkpoint=stop)
    assert not list(tmp_path.glob('*/run.json'))


def test_duplicate_json_and_oversize_refused(tmp_path):
    path = tmp_path/'request.json'; path.write_text('{"name":"A","name":"B"}')
    with pytest.raises(ValueError, match='duplicate'): read_laminate_request(path)
    path.write_bytes(b' '*(1024*1024+1))
    with pytest.raises(ValueError, match='oversized'): read_laminate_request(path)


def test_incomplete_draft_survives_roundtrip_and_blocks_analysis():
    document = document_from_request(example_laminate())
    model = request_from_document(document)
    assert model == example_laminate()
    document['material_rows'][0][2] = '1e-'
    document['ply_rows'][0][2] = ''
    restored = validate_laminate_document(json.loads(json.dumps(document)))
    assert restored == document
    with pytest.raises(ValueError): request_from_document(restored)
    restored['loads'][0] = '1'*81
    with pytest.raises(ValueError): validate_laminate_document(restored)


def coreweave_study():
    return dict(schema_version=1, panel_id='Benchmark panel', stress_source='Explicit coupon loads',
        material=dict(id='demo', source='Not qualified', ply_thickness_mm=.125,
                      e1_gpa=135, e2_gpa=10, g12_gpa=5, nu12=.3),
        zones=[dict(id='skin', bounds_mm=[0, 0, 100, 100], target_thickness_mm=1,
                    reference_thickness_mm=1, load_cases=[dict(id='N1', stress_mpa=[10, 2, 1])])])


def test_coreweave_explicit_candidate_has_loads_and_identity(monkeypatch):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    raw = json.dumps(coreweave_study()).encode()
    model = from_coreweave_candidate(raw, 'skin', 'N1')
    assert model.membrane_n_per_m == (10000, 2000, 1000)
    assert len(model.plies) == 8
    assert model.origin.study_sha256 == sha256(raw).hexdigest()
    result = analyze_laminate(model)
    assert result['areal_mass_kg_m2'] is None
    assert max(result['checks'].values()) < 1e-12
    model.plies[0].angle_deg = 25
    assert analyze_laminate(model)['request_sha256'] != result['request_sha256']
    assert model.origin.study_sha256 == sha256(raw).hexdigest()


@pytest.mark.parametrize('zone,case,loads', [
    ('X-dominant', 'axial', (60000, 4000, 0)),
    ('Shear-dominant', 'positive shear', (0, 0, 35000)),
    ('Shear-dominant', 'negative shear', (0, 0, -35000)),
])
def test_bundled_coreweave_transfer_and_replay(monkeypatch, tmp_path, zone, case, loads):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    raw = (root/'examples/panel.json').read_bytes()
    model = from_coreweave_candidate(raw, zone, case)
    assert model.membrane_n_per_m == loads
    assert model.origin.study_sha256 == sha256(raw).hexdigest()
    assert model.plies == model.plies[::-1]
    restored = request_from_document(document_from_request(model))
    assert restored == model
    assert read_laminate_run(save_laminate_run(restored, tmp_path))['result']['passed']


@pytest.mark.parametrize('thickness', [.125, .15, .2, .25])
def test_coreweave_symmetric_coupling_roundoff(monkeypatch, thickness):
    root = Path(__file__).resolve().parents[3]/'software/coreweave'
    monkeypatch.syspath_prepend(str(root))
    data = json.loads((root/'examples/panel.json').read_bytes())
    data['material']['ply_thickness_mm'] = thickness
    data['zones'] = data['zones'][:1]
    for count in range(8, 61, 2):
        data['zones'][0]['target_thickness_mm'] = round(count*thickness, 6)
        request = from_coreweave_candidate(json.dumps(data).encode(), 'X-dominant', 'axial')
        assert len(request.plies) == count
        assert analyze_laminate(request)['passed']


@pytest.mark.parametrize('block', ['a_n_per_m', 'b_n', 'd_n_m'])
def test_coreweave_stiffness_mismatch_rejected(monkeypatch, block):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]/'software/coreweave'))
    from oxcart_coreweave import model
    raw = json.dumps(coreweave_study()).encode()
    report = model.analyze(raw)
    report['zones'][0][block][0][0] += 1
    monkeypatch.setattr(model, 'analyze', lambda _: report)
    with pytest.raises(ValueError, match='stiffness|coupling'):
        from_coreweave_candidate(raw, 'skin', 'N1')


def test_coreweave_wrong_zone_and_manufacturing_schedule_refused(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]/'software/coreweave'))
    with pytest.raises(ValueError): from_coreweave_candidate(json.dumps(coreweave_study()).encode(), 'absent', 'N1')
    with pytest.raises(ValueError): from_coreweave_candidate(b'{"plies":[],"core":null}', 'skin', 'N1')


def test_qt_laminate_authoring_and_restore(tmp_path):
    import os, subprocess
    pytest.importorskip('PySide6')
    helper = Path(__file__).with_name('qt_composite_laminate_acceptance.py')
    run = subprocess.run([sys.executable, str(helper), str(tmp_path)], capture_output=True, text=True,
        timeout=60, env=dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen'))
    assert run.returncode == 0, run.stdout+run.stderr
    assert (tmp_path/'laminate-ui-passed.txt').read_text() == 'passed'
