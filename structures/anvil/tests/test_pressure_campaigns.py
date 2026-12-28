"""Portable campaign identity, bounded snapshots and independent replay gates."""
import hashlib
import json
from pathlib import Path
import shutil

import numpy as np
import pytest

from anvil.cfd_transfer import _digest
from anvil.solids import SolidCase
import anvil.pressure_envelopes as envelopes
import anvil.pressure_campaign_archives as archives
from anvil.pressure_campaigns import (read_pressure_campaign, save_pressure_campaign,
    review_campaign_sources, validate_campaign_draft)
from test_cfd_transfer import interface


@pytest.fixture
def runs(tmp_path, monkeypatch):
    _, case = interface()
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
    sources = []
    for index in (1, 2):
        root = tmp_path/f'run{index}'
        write(root/'solid/request.json', case.model_dump(mode='json'))
        write(root/'solid/result.json', dict(passed=True, checks={'balance': 0.},
            displacement_m=[[float(index), 0, 0]]*10, nodal_von_mises_pa=[10.*index]*10,
            ip_von_mises_pa=[[1.*index, 2.*index, 3.*index, 4.*index]]))
        write(root/'solid/native/model.dat', {'synthetic': index})
        write(root/'solid/run.json', {'files': {name: hashlib.sha256((root/'solid'/name).read_bytes()).hexdigest()
            for name in ('request.json', 'result.json', 'native/model.dat')}})
        transfer = dict(pressure_sha256=str(index)*64, source_case_sha256='b'*64, mapped_case_sha256='c'*64)
        write(root/'transfer.json', transfer)
        write(root/'unloaded-case.json', case.model_dump(mode='json'))
        packet = dict(source_run_id=f'run-{index}', source_execution_sha256=str(index)*64,
                      marker='wall', reference_pressure_pa=100000.)
        write(root/'pressure.json', packet); write(root/'cfd/pressure.json', packet)
        write(root/'cfd/source/native-evidence.json', {'synthetic': index})
        sources.append(dict(label=f'Case {index}', directory=str(root)))
    calls = []
    def replay(directory, *, checkpoint):
        checkpoint(); root = Path(directory); calls.append(root)
        return dict(case=SolidCase.model_validate_json((root/'solid/request.json').read_bytes()),
            result=json.loads((root/'solid/result.json').read_text()),
            transfer=json.loads((root/'transfer.json').read_text()),
            pressure=json.loads((root/'pressure.json').read_text()),
            report=json.loads((root/'solid/run.json').read_text()))
    monkeypatch.setattr(envelopes, 'read_one_way_run', replay)
    monkeypatch.setattr(archives, 'read_one_way_run', replay)
    return sources, calls


def test_save_move_reopen_replays_only_embedded_evidence(runs, tmp_path):
    sources, calls = runs
    before = review_campaign_sources(sources)
    campaign = save_pressure_campaign('Two loads', before['campaign_sources'], tmp_path/'exports')
    moved = tmp_path/'moved-campaign'
    assert campaign.resolve().is_relative_to(tmp_path.resolve()) and moved.resolve().is_relative_to(tmp_path.resolve())
    campaign.rename(moved)
    calls.clear()
    reopened = read_pressure_campaign(moved)
    assert calls and all(path.is_relative_to(moved) for path in calls)
    assert reopened['campaign_name'] == 'Two loads'
    assert [s['evidence_sha256'] for s in reopened['campaign_sources']] == [s['evidence_sha256'] for s in before['campaign_sources']]
    np.testing.assert_array_equal(reopened['fields']['displacement_m'], before['fields']['displacement_m'])
    assert reopened['pins'] != before['pins']  # Display/export pins deliberately include paths.
    assert all(Path(s['directory']).is_relative_to(moved) for s in reopened['sources'])


def test_save_returns_review_bound_to_published_directory(runs, tmp_path):
    sources, _ = runs
    review = save_pressure_campaign('Retained', sources, tmp_path/'exports', return_review=True)
    folder = Path(review['campaign_directory'])
    assert folder.is_dir() and not folder.name.startswith('.')
    refreshed = envelopes.compare_pressure_cases(review['sources'], expected_pins=review['pins'])
    np.testing.assert_array_equal(refreshed['fields']['displacement_m'], review['fields']['displacement_m'])


def test_labels_can_change_without_relabelling_source_identity(runs, tmp_path):
    sources, _ = runs
    reviewed = review_campaign_sources(sources)['campaign_sources']
    old = reviewed[0]['evidence_sha256']; reviewed[0]['label'] = 'New label'
    result = review_campaign_sources(reviewed)
    assert result['campaign_sources'][0]['evidence_sha256'] == old
    assert result['cases'][0]['label'] == 'New label'


def test_changed_native_source_refused_before_capture(runs, tmp_path):
    sources, _ = runs
    reviewed = review_campaign_sources(sources)['campaign_sources']
    report = Path(sources[0]['directory'])/'solid/run.json'
    data = json.loads(report.read_text()); data['changed'] = True
    report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='Campaign evidence changed'):
        save_pressure_campaign('Old review', reviewed, tmp_path/'exports')
    assert not (tmp_path/'exports').exists()


@pytest.mark.parametrize('change', ['file', 'missing', 'extra', 'mesh_hash', 'stable_pin'])
def test_tampered_campaign_refused(runs, tmp_path, change):
    sources, _ = runs
    campaign = save_pressure_campaign('Bound evidence', sources, tmp_path/'exports')
    if change == 'file': (campaign/'cases/01/solid/native/model.dat').write_text('edited')
    elif change == 'missing': (campaign/'cases/01/solid/native/model.dat').unlink()
    elif change == 'extra': (campaign/'extra.txt').write_text('unexpected')
    else:
        path = campaign/'campaign.json'; data = json.loads(path.read_text())
        if change == 'mesh_hash': data['mesh_sha256'] = 'f'*64
        else: data['cases'][0]['evidence_sha256'] = 'f'*64
        path.write_text(json.dumps(data))
    with pytest.raises(ValueError): read_pressure_campaign(campaign)


@pytest.mark.parametrize('name', ['../escape', 'C:/escape', 'native\\escape', 'NUL.txt', 'nested/./file', 'file.'])
def test_snapshot_refuses_unsafe_native_inventory(runs, tmp_path, name):
    sources, _ = runs
    root = Path(sources[0]['directory'])
    report = root/'solid/run.json'; data = json.loads(report.read_text())
    data['files'][name] = 'a'*64; report.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='path'):
        archives.snapshot_pressure_run(root, tmp_path/'copy', expected_evidence_sha256='a'*64)
    assert not (tmp_path/'copy').exists()


def test_capture_excludes_unrelated_files_and_preserves_original(runs, tmp_path):
    sources, _ = runs
    root = Path(sources[0]['directory'])
    (root/'personal-note.txt').write_text('not a solver artifact')
    captured = archives.snapshot_pressure_run(root, tmp_path/'copy')
    assert not (tmp_path/'copy/personal-note.txt').exists()
    assert (root/'personal-note.txt').read_text() == 'not a solver artifact'
    assert len(captured['files']) > 5


def test_snapshot_budget_and_cancellation(runs, tmp_path, monkeypatch):
    sources, _ = runs
    monkeypatch.setattr(archives, 'MAX_FILE_BYTES', 1)
    with pytest.raises(ValueError, match='budget'):
        archives.snapshot_pressure_run(sources[0]['directory'], tmp_path/'oversized')
    def stop(): raise InterruptedError('stop')
    with pytest.raises(InterruptedError):
        save_pressure_campaign('Canceled', sources, tmp_path/'exports', checkpoint=stop)
    assert not (tmp_path/'exports').exists()


def test_changed_source_during_snapshot_is_refused(runs, tmp_path):
    sources, _ = runs
    with pytest.raises(ValueError, match='changed during capture'):
        archives.snapshot_pressure_run(sources[0]['directory'], tmp_path/'copy', expected_evidence_sha256='f'*64)


def test_cancel_after_copy_does_not_publish_campaign(runs, tmp_path):
    sources, _ = runs
    def stop():
        if list((tmp_path/'exports').glob('.pressure-campaign-*/cases/01/pressure.json')):
            raise InterruptedError('after first snapshot file')
    with pytest.raises(InterruptedError):
        save_pressure_campaign('Canceled', sources, tmp_path/'exports', checkpoint=stop)
    assert not list((tmp_path/'exports').glob('pressure-campaign-*'))


def test_output_inside_source_is_refused(runs):
    sources, _ = runs
    with pytest.raises(ValueError, match='outside'):
        save_pressure_campaign('Wrong output', sources, Path(sources[0]['directory'])/'nested')


def test_invalid_and_incomplete_draft_policy():
    value = validate_campaign_draft(dict(name='', cases=[dict(label='', directory='')]))
    assert value['name'] == value['cases'][0]['label'] == ''
    assert value['cases'][0]['evidence_sha256'] is None
    with pytest.raises(ValueError): validate_campaign_draft(dict(name='x'*121))
    with pytest.raises(ValueError): validate_campaign_draft(dict(cases=[dict(directory='bad\0path')]))
    with pytest.raises(ValueError): validate_campaign_draft(dict(cases=[dict(label='a')]*17))
    with pytest.raises(ValueError): validate_campaign_draft(dict(kind='unrecognized'))


def test_draft_has_no_successful_result_state():
    with pytest.raises(ValueError): validate_campaign_draft(dict(passed=True))


def test_symlink_source_member_is_refused(runs, tmp_path):
    sources, _ = runs
    root = Path(sources[0]['directory']); target = tmp_path/'external.txt'; target.write_text('outside')
    link = root/'cfd/source/link'
    try: link.symlink_to(target)
    except OSError: pytest.skip('Host does not grant symlink creation')
    with pytest.raises(ValueError, match='links|reparse'):
        archives.snapshot_pressure_run(root, tmp_path/'copy', expected_evidence_sha256='f'*64)


def test_qt_campaign_workflows(tmp_path):
    import os, subprocess, sys
    pytest.importorskip('PySide6'); pytest.importorskip('pyvistaqt')
    result = subprocess.run([sys.executable, str(Path(__file__).with_name('qt_pressure_campaign_acceptance.py')), str(tmp_path)],
        capture_output=True, text=True, timeout=90,
        env=dict(os.environ, QT_QPA_PLATFORM='windows' if sys.platform == 'win32' else 'offscreen'))
    assert result.returncode == 0, result.stdout+result.stderr
    assert (tmp_path/'campaign-ui-passed.txt').read_text() == 'passed'
