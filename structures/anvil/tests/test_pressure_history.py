"""Source identity, derived loads, history validation and retained lifecycle."""
from copy import deepcopy
import json
from pathlib import Path
from threading import Event

import numpy as np
import pytest

from anvil.cfd_transfer import map_pressure, _digest
from anvil.solids import applied_forces
from anvil.pressure_campaign_archives import evidence_digest
from anvil import pressure_history as history
from test_cfd_transfer import interface


@pytest.fixture
def source(tmp_path, monkeypatch):
    packet, unloaded = interface()
    mapped, audit = map_pressure(packet, unloaded, 'wall')
    packet.update(source_run_id='source-a', source_execution_sha256='a'*64)
    loaded = dict(case=mapped, result={'passed': True}, transfer=audit,
                  pressure=packet, report={'files': {'native/model.dat': 'b'*64}})
    monkeypatch.setattr(history, 'read_one_way_run', lambda *a, **k: deepcopy(loaded))
    def capture(directory, output, *, expected_evidence_sha256, checkpoint):
        checkpoint()
        if evidence_digest(loaded) != expected_evidence_sha256:
            raise ValueError('Pressure source changed after preview')
        Path(output).mkdir()
        return dict(directory=Path(output), evidence_sha256=evidence_digest(loaded), files={})
    monkeypatch.setattr('anvil.pressure_campaign_archives.snapshot_pressure_run', capture)
    return tmp_path/'source', loaded


@pytest.mark.parametrize('analysis', ['nonlinear', 'forced'])
def test_pressure_pattern_preserves_material_supports_and_force_moment(source, analysis):
    path, loaded = source
    before = loaded['case'].model_dump(mode='json')
    preview = history.preview_pressure_history(path, dict(analysis=analysis, force_scale=2))
    request = preview['request']
    np.testing.assert_allclose(applied_forces(request.case), 2*applied_forces(loaded['case']), rtol=1e-14, atol=0)
    assert request.case.surface_loads == []
    assert request.case.material == loaded['case'].material
    assert request.case.supports == loaded['case'].supports
    assert loaded['case'].model_dump(mode='json') == before
    assert preview['source_evidence_sha256'] == evidence_digest(loaded)
    assert 'not transient CFD' in preview['scope']
    if analysis == 'forced':
        np.testing.assert_allclose(request.times, [0, .0002, .0004, .0006, .0008])


@pytest.mark.parametrize('settings', [
    dict(analysis='forced', dt_s=0), dict(analysis='forced', density_kg_m3=-1),
    dict(analysis='forced', damping_ratio=1), dict(analysis='forced', modes=21),
    dict(analysis='forced', load_factors=[0, float('nan'), 1]),
    dict(analysis='forced', load_factors=[0, 1e7, 0]),
    dict(analysis='forced', load_factors=[0, 1]), dict(analysis='forced', load_factors=[0]*302),
    dict(analysis='nonlinear', initial_increment=.5, maximum_increment=.1),
    dict(analysis='nonlinear', force_scale=0), dict(analysis='nonlinear', plastic_curve=[]),
])
def test_existing_physics_limits_are_preserved(source, settings):
    with pytest.raises(ValueError): history.preview_pressure_history(source[0], settings)


def test_dynamic_loads_on_constrained_dofs_are_not_silently_dropped(source):
    path, loaded = source
    from anvil.solids import SolidSupport
    loaded['case'].supports.append(SolidSupport(node=0, dofs=(1,2,3)))
    with pytest.raises(ValueError, match='constrained'):
        history.preview_pressure_history(path, dict(analysis='forced'))


def test_prepare_and_reopen_bind_recipe_to_source(source, tmp_path):
    path, loaded = source
    preview = history.preview_pressure_history(path, dict(analysis='forced'))
    folder = history.prepare_pressure_history(path, preview['settings'], tmp_path/'out',
        expected_source_sha256=preview['source_evidence_sha256'])
    reopened = history.read_pressure_history(folder)
    assert reopened['native'] is None and reopened['state']['passed'] is False
    assert reopened['request'] == preview['request']
    assert reopened['recipe']['source_run_id'] == 'source-a'
    assert reopened['recipe']['pressure_sha256'] == loaded['transfer']['pressure_sha256']


@pytest.mark.parametrize('target', ['recipe', 'request', 'source', 'state'])
def test_reopen_rejects_tampered_evidence_or_false_completion(source, tmp_path, target):
    path, loaded = source
    preview = history.preview_pressure_history(path, dict(analysis='nonlinear'))
    folder = history.prepare_pressure_history(path, preview['settings'], tmp_path/'out',
        expected_source_sha256=preview['source_evidence_sha256'])
    if target == 'source': loaded['transfer']['pressure_sha256'] = 'c'*64
    else:
        name = {'recipe': 'recipe.json', 'request': 'request.json', 'state': 'history.json'}[target]
        data = json.loads((folder/name).read_text())
        if target == 'recipe': data['settings']['force_scale'] = 3
        if target == 'request': data['case']['forces'][0]['force_n'][2] += 1
        if target == 'state': data['passed'] = True
        (folder/name).write_text(json.dumps(data))
    with pytest.raises(ValueError): history.read_pressure_history(folder)


def test_changed_source_after_preview_is_refused(source, tmp_path):
    path, loaded = source
    preview = history.preview_pressure_history(path, dict(analysis='forced'))
    loaded['report']['files']['native/model.dat'] = 'c'*64
    with pytest.raises(ValueError, match='changed'):
        history.prepare_pressure_history(path, preview['settings'], tmp_path/'out',
            expected_source_sha256=preview['source_evidence_sha256'])
    state = json.loads(next((tmp_path/'out').glob('*/history.json')).read_text())
    assert state['status'] == 'failed' and state['passed'] is False


def test_late_native_cancellation_does_not_publish_result(source, tmp_path, monkeypatch):
    path, _ = source
    preview = history.preview_pressure_history(path, dict(analysis='nonlinear'))
    cancel = Event()
    def solve(request, folder, **kwargs):
        output = folder/'fake-native'; output.mkdir()
        cancel.set()
        return output
    monkeypatch.setattr('anvil.solid_nonlinear.solve_nonlinear', solve)
    with pytest.raises(InterruptedError):
        history.run_pressure_history(path, preview['settings'], tmp_path/'out',
            expected_source_sha256=preview['source_evidence_sha256'], cancel_event=cancel)
    folder = next((tmp_path/'out').glob('pressure-history-*'))
    assert (folder/'analysis').is_dir()
    state = json.loads((folder/'history.json').read_text())
    assert state['status'] == 'canceled' and state['passed'] is False
    with pytest.raises(ValueError, match='incomplete'): history.read_pressure_history(folder)


def test_output_cannot_mutate_source(source):
    path, _ = source
    preview = history.preview_pressure_history(path, dict(analysis='nonlinear'))
    with pytest.raises(ValueError, match='outside'):
        history.prepare_pressure_history(path, preview['settings'], path/'runs',
            expected_source_sha256=preview['source_evidence_sha256'])


def test_drafts_preserve_incomplete_text_but_cannot_claim_verification():
    draft = dict(kind='pressure_history_draft', version=1, analysis='forced',
                 fields={key: '' for key in history.DRAFT_FIELD_LIMITS})
    draft['fields']['dt'] = 'unfinished'
    assert history.validate_pressure_history_draft(draft) == draft
    bad = deepcopy(draft); bad['verified'] = True
    with pytest.raises(ValueError): history.validate_pressure_history_draft(bad)
    bad = deepcopy(draft); bad['fields']['factors'] = '1'*8193
    with pytest.raises(ValueError): history.validate_pressure_history_draft(bad)
    bad = deepcopy(draft); bad['analysis'] = []
    with pytest.raises(ValueError): history.validate_pressure_history_draft(bad)


def test_qt_pressure_history_draft_and_cancellation(tmp_path):
    import os, subprocess, sys
    pytest.importorskip('PySide6')
    helper = Path(__file__).with_name('qt_pressure_history_acceptance.py')
    result = subprocess.run([sys.executable, str(helper), str(tmp_path)], capture_output=True, text=True,
        timeout=60, env=dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen'))
    assert result.returncode == 0, result.stdout+result.stderr
