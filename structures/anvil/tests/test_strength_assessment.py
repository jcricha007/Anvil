"""Independent closed-form criteria and source/provenance adversarial checks."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from anvil.composite_laminates import LaminateRequest
from anvil.composite_laminate_archives import save_laminate_run
from anvil.strength_models import (AllowablesCard, StrengthRequest, ISO_KEYS, PLANE_KEYS,
    SPACE_KEYS, stress_demands, assess_strength, request_template, digest)
from anvil.strength_sources import StrengthSource, read_strength_source, source_from_checked
from anvil.strength_archives import save_strength_run, read_strength_run, export_strength_csv
from anvil.strength_documents import validate_strength_document, empty_strength_document
from anvil.pressure_campaign_archives import inventory


ENV = dict(temperature_k=293.15, condition='Dry; illustrative verification only')


def authored(source, *, values=None, factor=1):
    value = request_template(source)
    value['environment'] = ENV; value['load_factor'] = factor
    for key, card in value['cards'].items():
        card.update(source='Synthetic closed-form test; not aircraft design data', revision='test-1',
            qualification='unqualified', qualification_basis='No test program or certification', environment=ENV)
        card['values_pa'] = values or {name: 100e6 for name in card['values_pa']}
    return StrengthRequest.model_validate(value)


def field(stress, kind='isotropic'):
    return StrengthSource('solid', '1'*64, '2'*64,
        {'test': {'kind': kind, 'sha256': '3'*64}}, ['test']*len(stress),
        np.asarray(stress, float), lambda i: dict(element_one_based=i+1, integration_point_one_based=1))


@pytest.mark.parametrize('sigma, expected', [
    ([100, 0, 0, 0, 0, 0], [100, 100, 0, 50]),
    ([-100, 0, 0, 0, 0, 0], [100, 0, 100, 50]),
    ([40, 40, 40, 0, 0, 0], [0, 40, 0, 0]),
    ([0, 0, 0, 60, 0, 0], [60*np.sqrt(3), 60, 60, 60]),
    ([80, 20, -40, 0, 0, 0], [60*np.sqrt(3), 80, 40, 60])])
def test_primary_source_invariant_benchmarks(sigma, expected):
    # SOLIDWORKS published von-Mises principal-stress formula and pure-shear
    # threshold sigma_y/sqrt(3); maximum shear is (pmax-pmin)/2. Independent
    # exact principal stresses above do not call the production eigenproblem.
    actual = stress_demands([sigma], 'isotropic')
    np.testing.assert_allclose([actual[k][0] for k in ISO_KEYS], expected, atol=1e-12)


def test_rotation_invariance_and_unit_scaling():
    tensor = np.array([[80., 15., -12.], [15., -50., 7.], [-12., 7., 25.]])*1e6
    q, _ = np.linalg.qr(np.array([[1., 2., 3.], [-2., 1., 4.], [3., 1., -1.]]))
    components = lambda s: [s[0, 0], s[1, 1], s[2, 2], s[0, 1], s[0, 2], s[1, 2]]
    original = field([components(tensor)]); rotated = field([components(q.T@tensor@q)])
    r1 = assess_strength(authored(original), original)
    r2 = assess_strength(authored(rotated), rotated)
    for first, second in zip(r1['criteria'], r2['criteria']):
        assert first['utilization'] == pytest.approx(second['utilization'], rel=1e-14)
    for scale in (1e-8, 1e5):
        scaled = field(original.stress*scale)
        result = assess_strength(authored(scaled, values={k: 100e6*scale for k in ISO_KEYS}), scaled)
        assert result['governing']['reserve_factor'] == pytest.approx(r1['governing']['reserve_factor'])


def test_load_factor_reserve_factor_and_governing_location():
    source = field([[20e6, 0, 0, 0, 0, 0], [-80e6, 0, 0, 0, 0, 0]])
    result = assess_strength(authored(source, factor=1.5, values={
        'principal_tension': 90e6, 'principal_compression': 60e6}), source)
    governing = result['governing']
    assert governing['criterion'] == 'principal_compression'
    assert governing['location'] == {'element_one_based': 2, 'integration_point_one_based': 1}
    assert governing['factored_demand_pa'] == 120e6
    assert governing['reserve_factor'] == .5
    assert governing['margin'] == -.5
    assert governing['threshold_total_load_factor'] == .75
    assert result['status'] == 'allowable_exceeded'
    # The threshold is the additional proportional factor, not 1 - utilization.
    limit = replace(source, stress=source.stress*governing['reserve_factor'])
    assert assess_strength(authored(limit, factor=1.5, values={
        'principal_tension': 90e6, 'principal_compression': 60e6}), limit)['governing']['utilization'] == 1


@pytest.mark.parametrize('kind, keys', [('isotropic', ISO_KEYS),
    ('orthotropic_plane_stress', PLANE_KEYS), ('orthotropic_3d', SPACE_KEYS)])
def test_zero_load_is_explicit_unbounded_not_json_infinity(kind, keys):
    source = field(np.zeros((3, 6)), kind)
    result = assess_strength(authored(source), source)
    assert result['status'] == 'within_declared_allowables'
    assert set(row['criterion'] for row in result['criteria']) == set(keys)
    for row in result['criteria']:
        assert row['reserve_factor'] is None and row['margin'] is None
        assert row['utilization'] == 0 and row['threshold_total_load_factor'] is None
        assert row['reserve_factor_state'] == 'zero_demand_unbounded'
    json.dumps(result, allow_nan=False)


def test_composite_sign_dependent_max_stress_and_three_dimensional_shear():
    # Explicit normal/shear comparisons, no interaction or square-root RF.
    source = field([[30e6, -20e6, 15e6, -5e6, 12e6, -6e6]], 'orthotropic_3d')
    values = dict(tension_1=120e6, compression_1=90e6, tension_2=40e6,
        compression_2=50e6, tension_3=45e6, compression_3=60e6,
        shear_12=25e6, shear_13=20e6, shear_23=30e6)
    result = assess_strength(authored(source, values=values), source)
    rows = {r['criterion']: r for r in result['criteria']}
    for key, expected in dict(tension_1=.25, compression_1=0, tension_2=0,
        compression_2=.4, tension_3=1/3, compression_3=0, shear_12=.2,
        shear_13=.6, shear_23=.2).items():
        assert rows[key]['utilization'] == pytest.approx(expected)
    assert result['governing']['criterion'] == 'shear_13'
    assert result['governing']['reserve_factor'] == pytest.approx(5/3)
    with pytest.raises(ValueError, match='transverse'):
        stress_demands(source.stress, 'orthotropic_plane_stress')


@pytest.mark.parametrize('mutation', [
    lambda v: v['cards']['test'].update(source=' '),
    lambda v: v['cards']['test'].update(revision=''),
    lambda v: v['cards']['test'].update(qualification='qualified'),
    lambda v: v['cards']['test'].update(units='MPa'),
    lambda v: v['cards']['test']['values_pa'].update(von_mises_yield=0),
    lambda v: v['cards']['test']['values_pa'].update(von_mises_yield=float('nan')),
    lambda v: v['cards']['test']['values_pa'].update(von_mises_yield=True),
    lambda v: v['cards']['test']['environment'].update(temperature_k=373.15),
    lambda v: v.update(load_factor=-1),
    lambda v: v.update(load_factor=0)])
def test_missing_or_invalid_allowables_do_not_evaluate(mutation):
    source = field([[1, 0, 0, 0, 0, 0]])
    data = deepcopy(authored(source).model_dump(mode='json')); mutation(data)
    with pytest.raises(ValueError): StrengthRequest.model_validate(data)
    with pytest.raises(ValueError): StrengthRequest.model_validate(request_template(source))


def test_material_and_case_identity_are_not_just_display_names():
    source = field([[1, 0, 0, 0, 0, 0]])
    request = authored(source)
    for changed in [replace(source, case_sha256='4'*64), replace(source, evidence_sha256='5'*64),
        replace(source, materials={'test': {'kind': 'isotropic', 'sha256': '6'*64}}),
        replace(source, materials={'different': {'kind': 'isotropic', 'sha256': '3'*64}})]:
        with pytest.raises(ValueError): assess_strength(request, changed)


def test_solid_tensor_order_and_physical_ip_location_adapter():
    # Adapter-only regression: deliberately not a fabricated native archive.
    from anvil.solids import SolidCase, GAUSS
    from anvil.io import case_digest
    case = SolidCase.model_validate_json((Path(__file__).parent/'fixtures/solid_native/request.json').read_bytes())
    identity = case_digest(case)
    result = dict(passed=True, request_sha256=identity, kind='solid_result', units='SI',
        stress_components=['xx', 'yy', 'zz', 'xy', 'yz', 'zx'],
        ip_stress_pa=np.tile([1., 2., 3., 4., 5., 6.], (1, 4, 1)).tolist())
    source = source_from_checked('solid', dict(case=case, result=result,
        report=dict(passed=True, request_sha256=identity)))
    np.testing.assert_array_equal(source.stress[0], [1, 2, 3, 4, 6, 5])
    corners = np.asarray(case.mesh.nodes)[list(case.mesh.tetrahedra[0][:4])]
    np.testing.assert_allclose(source.location(0)['position_m'], GAUSS[0]@corners)
    result['stress_components'] = ['xx', 'yy', 'zz', 'xy', 'xz', 'yz']
    with pytest.raises(ValueError, match='convention'):
        source_from_checked('solid', dict(case=case, result=result,
            report=dict(passed=True, request_sha256=identity)))


def laminate_request(angle=0, load=(1000., -200., 100.)):
    return LaminateRequest(materials={'p': dict(name='Illustrative ply', source='Closed-form fixture',
        e1_pa=135e9, e2_pa=10e9, g12_pa=5e9, nu12=.3)},
        plies=[dict(material='p', thickness_m=.001, angle_deg=angle)],
        membrane_n_per_m=load, moment_n=(.1, 0, 0))


@pytest.fixture
def section(tmp_path):
    path = save_laminate_run(laminate_request(), tmp_path/'section')
    source = read_strength_source('laminate_section', path)
    return path, source, authored(source)


def test_laminate_bending_face_governs_with_closed_form_stress(section):
    path, source, request = section
    result = assess_strength(request, source)
    # sigma_x(z=h/2)=Nx/h + 6 Mx/h^2 = 1.6 MPa, compression_y=.2 MPa.
    row = next(r for r in result['criteria'] if r['criterion'] == 'tension_1')
    assert row['factored_demand_pa'] == pytest.approx(1.6e6)
    assert row['location']['face'] == 'positive_z'
    assert row['location']['z_m'] == .0005
    assert row['reserve_factor'] == pytest.approx(62.5)
    assert result['sample_count'] == 2


def test_rotated_section_uses_ply_material_axes(tmp_path):
    # Pure uniaxial off-axis 30 degree ply: sigma11=.75 MPa,
    # sigma22=.25 MPa, tau12=-sqrt(3)/4 MPa, independently tensor-transformed.
    case = laminate_request(30, (1000., 0., 0.)); case.moment_n = (0, 0, 0)
    source = read_strength_source('laminate_section', save_laminate_run(case, tmp_path))
    np.testing.assert_allclose(source.stress[:, [0, 1, 3]],
        np.tile([.75e6, .25e6, -np.sqrt(3)/4*1e6], (2, 1)), rtol=1e-13)
    values = dict(tension_1=100e6, compression_1=50e6, tension_2=1e6,
        compression_2=1e6, shear_12=.5e6)
    result = assess_strength(authored(source, values=values), source)
    assert result['governing']['criterion'] == 'shear_12'
    assert result['governing']['reserve_factor'] == pytest.approx(2/np.sqrt(3))
    assert result['governing']['location']['angle_deg'] == 30


def test_portable_archive_relocates_and_replays_after_original_removed(section, tmp_path):
    path, source, request = section
    archive = save_strength_run(request, path, tmp_path/'assessments')
    renamed = tmp_path/'relocated'
    assert archive.resolve().is_relative_to(tmp_path.resolve())
    assert renamed.resolve().is_relative_to(tmp_path.resolve())
    shutil.move(str(archive), str(renamed))
    # Resolve and verify both cleanup targets are inside the fixture workspace.
    assert path.resolve().is_relative_to(tmp_path.resolve())
    shutil.rmtree(path)
    loaded = read_strength_run(renamed)
    assert loaded['result'] == assess_strength(request, source)
    target = export_strength_csv(renamed, tmp_path/'governing.csv')
    text = target.read_text()
    assert 'threshold_total_load_factor' in text and request.source_case_sha256 in text
    assert 'positive_z' in text and 'unqualified' in text
    with pytest.raises(ValueError, match='outside'): export_strength_csv(renamed, renamed/'change.csv')


def rehash_strength(root):
    report = json.loads((root/'run.json').read_text())
    members = inventory(root); members.pop('run.json')
    report['files'] = members
    (root/'run.json').write_text(json.dumps(report), encoding='utf-8')


@pytest.mark.parametrize('target', ['result', 'cards', 'native_source', 'case_binding'])
def test_rehashed_tampering_is_recomputed_and_rejected(section, tmp_path, target):
    path, source, request = section
    archive = save_strength_run(request, path, tmp_path/'assessments')
    if target == 'result':
        file = archive/'result.json'; value = json.loads(file.read_text())
        value['governing']['reserve_factor'] *= 2
    elif target == 'cards':
        file = archive/'request.json'; value = json.loads(file.read_text())
        value['cards']['p']['values_pa']['tension_1'] *= 2
    elif target == 'case_binding':
        file = archive/'request.json'; value = json.loads(file.read_text()); value['source_case_sha256'] = '9'*64
    else:
        file = archive/'source/result.json'; value = json.loads(file.read_text())
        value['plies'][0]['faces'][0]['stress_12_pa'][0] *= 2
    file.write_text(json.dumps(value), encoding='utf-8')
    if target == 'native_source':
        from hashlib import sha256
        report_file = archive/'source/run.json'; report = json.loads(report_file.read_text())
        report['files']['result.json'] = sha256(file.read_bytes()).hexdigest()
        report_file.write_text(json.dumps(report), encoding='utf-8')
    rehash_strength(archive)
    with pytest.raises(ValueError): read_strength_run(archive)


def test_invalid_source_and_cancellation_do_not_complete_an_assessment(section, tmp_path):
    path, source, request = section
    with pytest.raises(ValueError): save_strength_run(request, path, path/'invalid')
    def cancel(): raise InterruptedError('test cancel')
    with pytest.raises(InterruptedError): save_strength_run(request, path, tmp_path/'canceled', checkpoint=cancel)
    assert not list((tmp_path/'canceled').glob('strength-*/run.json'))
    from anvil.composite_laminate_archives import read_laminate_run
    loaded = read_laminate_run(path); loaded['result']['passed'] = False
    with pytest.raises(ValueError, match='checked'): source_from_checked('laminate_section', loaded)


def test_csv_provenance_is_text_not_spreadsheet_formula(section, tmp_path):
    import csv
    path, source, request = section
    request.cards['p'].source = '=HYPERLINK("https://example.invalid", "fixture")'
    archive = save_strength_run(request, path, tmp_path/'csv-test')
    target = export_strength_csv(archive, tmp_path/'report.csv')
    with target.open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert all(row['allowable_source'].startswith("'=HYPERLINK") for row in rows)
    assert read_strength_run(archive)['request'].cards['p'].source.startswith('=HYPERLINK')


def test_raw_draft_preserves_incomplete_values_and_bounds():
    draft = empty_strength_document(); draft['request_text'] = '{ incomplete allowable: '
    assert validate_strength_document(draft) == draft
    for value in [dict(draft, unknown=1), dict(draft, request_text='x'*(1024*1024+1)),
                  dict(draft, source_directory='bad\x00path')]:
        with pytest.raises(ValueError): validate_strength_document(value)


def test_archive_rejects_extra_payload_and_linked_source(section, tmp_path):
    path, source, request = section
    archive = save_strength_run(request, path, tmp_path/'assessments')
    (archive/'extra.txt').write_text('unexpected')
    rehash_strength(archive)
    with pytest.raises(ValueError, match='Unexpected'): read_strength_run(archive)
    link = tmp_path/'linked'
    try: link.symlink_to(path, target_is_directory=True)
    except OSError: return  # Windows may disallow unprivileged symlink creation.
    with pytest.raises((ValueError, OSError)): save_strength_run(request, link, tmp_path/'linked-output')
