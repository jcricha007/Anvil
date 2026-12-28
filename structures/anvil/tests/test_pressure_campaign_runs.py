"""Captured batch pressure previews, native case sequencing and failure retention."""
import json
from pathlib import Path
import shutil
import threading

import pytest

import anvil.pressure_campaign_runs as runner
import anvil.pressure_campaign_archives as archives
from anvil.cfd_transfer import _digest
from test_cfd_transfer import interface
from test_pressure_campaigns import runs


@pytest.fixture
def preview(tmp_path, monkeypatch):
    packet, case = interface()
    request = runner.PressureCampaignRequest(case=case, region='wall', conditions=[
        dict(label=f'Load {index}', source=str(tmp_path/f'cfd-{index}'), marker='wall', reference_pressure_pa=100000.)
        for index in (1, 2)])
    def export(source, output, *, marker, reference_pressure_pa, **kwargs):
        output = Path(output); output.mkdir(); (output/'source').mkdir()
        data = dict(packet, marker=marker, reference_pressure_pa=reference_pressure_pa)
        (output/'pressure.json').write_text(json.dumps(data)); return data
    monkeypatch.setattr('whisper.pressure_exchange.export_pressure', export)
    monkeypatch.setattr('whisper.pressure_exchange.inspect_pressure',
                        lambda path, **kwargs: json.loads((Path(path)/'pressure.json').read_text()))
    reviewed = runner.prepare_pressure_campaign(request, tmp_path/'prepared')
    return request, reviewed


def test_preview_captures_all_sources_before_any_native_solve(preview):
    request, reviewed = preview
    loaded, state = runner.read_campaign_preview(reviewed['directory'],
        expected_request_sha256=reviewed['request_sha256'], expected_preview_sha256=reviewed['preview_sha256'])
    assert loaded == request and len(state['conditions']) == 2
    assert all(c['transfer']['source_case_sha256'] == _digest(request.case.model_dump(mode='json')) for c in state['conditions'])
    assert state['status'] == 'ready'


@pytest.mark.parametrize('changed', ['case', 'pressure', 'review'])
def test_edited_preview_is_refused_before_run(preview, tmp_path, monkeypatch, changed):
    _, reviewed = preview; folder = reviewed['directory']
    path = folder/('request.json' if changed == 'case' else 'pressure-01/pressure.json' if changed == 'pressure' else 'preview.json')
    data = json.loads(path.read_text())
    if changed == 'case': data['case']['material']['young_modulus_pa'] *= 2
    elif changed == 'pressure': data['absolute_pressure_pa'][0] += 1
    else: data['conditions'][0]['label'] = 'Changed'
    path.write_text(json.dumps(data))
    monkeypatch.setattr(runner, 'run_one_way', lambda *a, **k: pytest.fail('Native solve must not start'))
    with pytest.raises(ValueError):
        runner.run_pressure_campaign(folder, tmp_path/'runs', expected_request_sha256=reviewed['request_sha256'],
                                     expected_preview_sha256=reviewed['preview_sha256'])
    assert not (tmp_path/'runs').exists()


def test_sequential_cases_and_portable_completion(preview, runs, tmp_path, monkeypatch):
    _, reviewed = preview; sources, _ = runs
    calls = []
    def solve(bundle, case, region, output, **kwargs):
        index = len(calls); calls.append(kwargs)
        archive = Path(output)/str(index); archive.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(sources[index]['directory'], archive)
        return archive
    monkeypatch.setattr(runner, 'run_one_way', solve)
    monkeypatch.setattr(runner, 'read_one_way_run', archives.read_one_way_run)
    result = runner.run_pressure_campaign(reviewed['directory'], tmp_path/'runs',
        expected_request_sha256=reviewed['request_sha256'], expected_preview_sha256=reviewed['preview_sha256'])
    assert len(calls) == 2
    assert [c['expected_pressure_sha256'] for c in calls] == [c['pressure_sha256'] for c in reviewed['conditions']]
    state = json.loads((result['directory']/'campaign-run.json').read_text())
    assert state['status'] == 'verified' and [r['status'] for r in state['conditions']] == ['verified', 'verified']
    assert (result['campaign']/'campaign.json').is_file()


@pytest.mark.parametrize('cancel', [False, True])
def test_failure_stops_remaining_cases_and_keeps_status(preview, runs, tmp_path, monkeypatch, cancel):
    _, reviewed = preview; sources, _ = runs; calls = []; event = threading.Event()
    def solve(*args, **kwargs):
        calls.append(args)
        if cancel: event.set(); raise InterruptedError('stop')
        raise ValueError('native failure')
    monkeypatch.setattr(runner, 'run_one_way', solve)
    with pytest.raises((ValueError, InterruptedError)):
        runner.run_pressure_campaign(reviewed['directory'], tmp_path/'runs',
            expected_request_sha256=reviewed['request_sha256'], expected_preview_sha256=reviewed['preview_sha256'], cancel_event=event)
    assert len(calls) == 1
    folder = next((tmp_path/'runs').iterdir()); state = json.loads((folder/'campaign-run.json').read_text())
    expected = 'canceled' if cancel else 'failed'
    assert state['status'] == state['conditions'][0]['status'] == expected
    assert state['conditions'][1]['status'] == 'pending'
    assert not (folder/'portable').exists()


def test_batch_drafts_allow_incomplete_inputs_but_requests_do_not(preview):
    request, _ = preview
    assert runner.validate_campaign_run_draft(dict(name='', conditions=[dict(source='', reference_pressure_pa='')]))['name'] == ''
    with pytest.raises(ValueError): runner.validate_campaign_run_draft(dict(conditions=[dict(source='bad\0')]))
    with pytest.raises(ValueError): runner.validate_campaign_run_draft(dict(conditions=[{}]*17))
    data = request.model_dump(mode='json'); data['conditions'] = []
    with pytest.raises(ValueError): runner.PressureCampaignRequest.model_validate(data)
