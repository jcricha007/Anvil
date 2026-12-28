"""Scalar envelope semantics, provenance and export invalidation."""
from copy import deepcopy
import csv
import hashlib
import json

import numpy as np
import pytest

import anvil.pressure_envelopes as envelopes
from test_cfd_transfer import interface


@pytest.fixture
def studies(tmp_path, monkeypatch):
    _, case = interface()
    count = len(case.mesh.nodes)
    first = dict(case=case, report={'files': {'native/model.dat': 'a'*64}},
        result=dict(passed=True, checks={'balance': 0.}, displacement_m=[[1., 0, 0]]*count,
                    nodal_von_mises_pa=[10.]*count, ip_von_mises_pa=[[1., 2, 3, 4]]),
        transfer=dict(pressure_sha256='a'*64, source_case_sha256='b'*64, mapped_case_sha256='c'*64),
        pressure=dict(source_run_id='run-a', source_execution_sha256='d'*64,
                      marker='wall', reference_pressure_pa=100000.))
    second = deepcopy(first)
    second['result']['displacement_m'][0] = [-2., 0, 0]
    second['result']['displacement_m'][1] = [.5, 0, 0]
    second['result']['nodal_von_mises_pa'][1] = 20.
    second['result']['ip_von_mises_pa'] = [[8., 2, 3, 4]]
    second['pressure']['source_run_id'] = 'run-b'
    second['transfer']['pressure_sha256'] = 'e'*64
    sources = [dict(label='Alpha', directory=str(tmp_path/'a')),
               dict(label='Beta', directory=str(tmp_path/'b'))]
    loaded = {sources[0]['directory']: first, sources[1]['directory']: second}
    def replay(path, *, checkpoint):
        checkpoint()
        return deepcopy(loaded[path])
    monkeypatch.setattr(envelopes, 'read_one_way_run', replay)
    return sources, loaded


def test_independent_scalar_extrema_and_first_case_ties(studies):
    sources, loaded = studies
    result = envelopes.compare_pressure_cases(sources)
    np.testing.assert_array_equal(result['fields']['displacement_m'][:3], [2., 1, 1])
    np.testing.assert_array_equal(result['governing']['displacement_m'][:3], [2, 1, 1])
    np.testing.assert_array_equal(result['governing']['nodal_von_mises_pa'][:3], [1, 2, 1])
    np.testing.assert_array_equal(result['fields']['element_peak_von_mises_pa'], [8.])
    assert result['governing']['element_peak_von_mises_pa'].tolist() == [2]
    assert [c['source_run_id'] for c in result['cases']] == ['run-a', 'run-b']
    assert result['cases'][1]['pressure_sha256'] == 'e'*64
    assert loaded[sources[0]['directory']]['result']['displacement_m'][0] == [1., 0, 0]


@pytest.mark.parametrize('change', ['mesh', 'modulus', 'poisson', 'node_order'])
def test_incompatible_physics_are_rejected(studies, change):
    sources, loaded = studies
    case = loaded[sources[1]['directory']]['case']
    if change == 'mesh': case.mesh.nodes[0] = (.01, 0, 0)
    if change == 'node_order': case.mesh.tetrahedra[0] = tuple(reversed(case.mesh.tetrahedra[0]))
    if change == 'modulus': case.material.young_modulus_pa *= 2
    if change == 'poisson': case.material.poisson_ratio = .2
    with pytest.raises(ValueError, match='identical mesh'):
        envelopes.compare_pressure_cases(sources)


def test_aliases_and_support_variation_are_explicit(studies):
    sources, loaded = studies
    case = loaded[sources[1]['directory']]['case']
    case.mesh.face_regions['alias'] = case.mesh.face_regions['wall']
    case.material.name = 'Different label, same material'
    case.supports = case.supports[:-1]
    result = envelopes.compare_pressure_cases(sources)
    assert result['cases'][0]['supports_sha256'] != result['cases'][1]['supports_sha256']
    assert result['cases'][0]['support_count'] == result['cases'][1]['support_count']+1


@pytest.mark.parametrize('change', ['duplicate_label', 'duplicate_path', 'empty', 'too_many', 'label_control'])
def test_invalid_selections(studies, change):
    sources, _ = studies
    if change == 'duplicate_label': sources[1]['label'] = ' alpha '
    if change == 'duplicate_path': sources[1]['directory'] = sources[0]['directory']
    if change == 'empty': sources = []
    if change == 'too_many': sources *= 9
    if change == 'label_control': sources[1]['label'] = 'bad\nlabel'
    with pytest.raises(ValueError): envelopes.compare_pressure_cases(sources)


@pytest.mark.parametrize('change', ['nan', 'wrong_shape', 'negative', 'failed'])
def test_bad_results_and_replay_failure(studies, change):
    sources, loaded = studies
    result = loaded[sources[1]['directory']]['result']
    if change == 'nan': result['displacement_m'][0] = [float('nan'), 0, 0]
    if change == 'wrong_shape': result['ip_von_mises_pa'][0].pop()
    if change == 'negative': result['nodal_von_mises_pa'][0] = -1
    if change == 'failed': result['passed'] = False
    with pytest.raises(ValueError): envelopes.compare_pressure_cases(sources)


def test_cancellation_and_reader_refusal_propagate(studies, monkeypatch):
    sources, _ = studies
    def stop(): raise InterruptedError('stop')
    with pytest.raises(InterruptedError): envelopes.compare_pressure_cases(sources, checkpoint=stop)
    def bad(*a, **k): raise ValueError('native evidence failed')
    monkeypatch.setattr(envelopes, 'read_one_way_run', bad)
    with pytest.raises(ValueError, match='native evidence'): envelopes.compare_pressure_cases(sources)


@pytest.mark.parametrize('change', ['native', 'pressure', 'label', 'order'])
def test_export_rejects_changed_reviewed_sources(studies, tmp_path, change):
    sources, loaded = studies
    result = envelopes.compare_pressure_cases(sources)
    if change == 'native': loaded[sources[1]['directory']]['report']['files']['native/model.dat'] = 'f'*64
    if change == 'pressure': loaded[sources[1]['directory']]['transfer']['pressure_sha256'] = 'f'*64
    if change == 'label': sources[1]['label'] = 'Renamed'
    if change == 'order': sources.reverse()
    with pytest.raises(ValueError, match='changed since'):
        envelopes.export_pressure_envelope(sources, tmp_path/'output', expected_pins=result['pins'])
    assert not (tmp_path/'output').exists()


def test_export_csv_values_and_source_ledger(studies, tmp_path):
    sources, _ = studies
    result = envelopes.compare_pressure_cases(sources)
    folder = envelopes.export_pressure_envelope(sources, tmp_path/'output', expected_pins=result['pins'])
    manifest = json.loads((folder/'envelope.json').read_text())
    rows = list(csv.DictReader((folder/'nodes.csv').open()))
    assert float(rows[0]['max_displacement_m']) == 2
    assert rows[0]['displacement_case'] == '2'
    assert rows[1]['nodal_stress_case'] == '2'
    assert manifest['cases'] == result['cases']
    assert manifest['node_count'] == len(rows)
    for name, digest in manifest['files'].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize('stage', ['csv', 'manifest'])
def test_cancel_during_export_leaves_no_completion_manifest(studies, tmp_path, stage):
    sources, _ = studies
    result = envelopes.compare_pressure_cases(sources)
    def checkpoint():
        pattern = 'pressure-envelope-*' if stage == 'csv' else '*/envelope.pending.json'
        if list((tmp_path/'output').glob(pattern)):
            raise InterruptedError('canceled during write')
    with pytest.raises(InterruptedError):
        envelopes.export_pressure_envelope(sources, tmp_path/'output', expected_pins=result['pins'], checkpoint=checkpoint)
    assert not list((tmp_path/'output').glob('*/envelope.json'))


def test_qt_envelope_lifecycle(tmp_path):
    import os, subprocess, sys
    from pathlib import Path
    pytest.importorskip('PySide6'); pytest.importorskip('pyvistaqt')
    helper = Path(__file__).with_name('qt_pressure_envelope_acceptance.py')
    run = subprocess.run([sys.executable, str(helper), str(tmp_path)], capture_output=True,
        text=True, timeout=90, env=dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen'))
    assert run.returncode == 0, run.stdout+run.stderr
    assert (tmp_path/'envelope-ui-passed.txt').read_text() == 'passed'
