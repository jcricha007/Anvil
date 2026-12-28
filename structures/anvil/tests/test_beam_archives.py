"""Solver-free beam integrity/semantic checks using explicit source-format fixtures."""
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np
import pytest

from anvil.beam_archives import read_beam_run, export_beam_run, export_beam_csv
from anvil.beams import BeamCantilever
from anvil.cli import main
from anvil.models import CaseError
from anvil.mystran_beams import check_mystran_beam, export_beam
from test_mystran_beams import fake_beam_execution


@pytest.fixture
def beam_check(tmp_path, monkeypatch):
    b = BeamCantilever(angle_deg=37, axial_force_n=700, end_moment_nm=12, shear_factor=5/6)
    fake_beam_execution(monkeypatch, b)
    checked = check_mystran_beam(b, tmp_path/'checks', executable=sys.executable)
    def forbidden(*args, **kwargs):
        raise AssertionError('Review must not execute or locate any solver')
    monkeypatch.setattr('anvil.mystran_native._execute', forbidden)
    monkeypatch.setattr('anvil.mystran_native._executable', forbidden)
    monkeypatch.delenv('ANVIL_MYSTRAN_EXECUTABLE', raising=False)
    return checked.directory


def edit_json(folder, name, change, *, rehash=False):
    path = folder/name
    data = json.loads(path.read_text(encoding='utf-8')); change(data)
    path.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
    if rehash:
        report = json.loads((folder/'beam-check.json').read_text(encoding='utf-8'))
        report['files'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        (folder/'beam-check.json').write_text(json.dumps(report), encoding='utf-8')


def test_beam_run_reopen_portable_copy_csv_and_cli(beam_check, tmp_path, capsys):
    loaded = read_beam_run(beam_check/'beam-check.json')
    assert loaded.beam.angle_deg == 37 and loaded.report['native_version'] == '19.0.0'
    copied = export_beam_run(loaded, tmp_path/'portable')
    shutil.rmtree(beam_check)
    reopened = read_beam_run(copied)
    assert reopened.beam == loaded.beam and reopened.nodal == loaded.nodal
    assert reopened.report == loaded.report
    path = export_beam_csv(reopened, tmp_path/'nodes.csv')
    rows = list(csv.DictReader(path.open(encoding='utf-8', newline='')))
    assert len(rows) == loaded.beam.elements+1
    assert float(rows[-1]['uy_m']) == loaded.nodal.displacement_6dof[-1][1]
    assert float(rows[0]['reaction_mz_nm']) == loaded.nodal.spc_force_6dof[0][5]
    with pytest.raises(FileExistsError):
        export_beam_csv(reopened, path)
    assert main(['inspect-beam-run', str(copied)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['backend_version'] == '19.0.0' and payload['nodes'] == 5
    assert main(['copy-beam-run', str(copied), '--output', str(tmp_path/'second')]) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'verified_beam_run'
    assert main(['export-beam-csv', str(copied), '--output', str(tmp_path/'cli.csv')]) == 0
    capsys.readouterr()


@pytest.mark.parametrize('file', ['beam.json', 'native-nodal.json', 'reference.json', 'model.bdf', 'native/model.F06', 'manifest.json'])
def test_byte_tampering_rejected(beam_check, file):
    with (beam_check/file).open('ab') as stream:
        stream.write(b' ')
    with pytest.raises(CaseError, match='Checksum mismatch'):
        read_beam_run(beam_check)


@pytest.mark.parametrize('field,value', [('passed', False), ('status', 'comparison_failed'), ('native_solver_executed', False),
    ('native_version', '18.0.0'), ('native_process_exit_code', True), ('tolerance_relative', .1),
    ('scope', 'native_tri3_membrane_physical_checks'), ('oversize_artifacts', ['native/large']), ('beam_sha256', '0'*64)])
def test_report_provenance_and_status_fail_closed(beam_check, field, value):
    edit_json(beam_check, 'beam-check.json', lambda x: x.update({field: value}))
    with pytest.raises(CaseError):
        read_beam_run(beam_check)


@pytest.mark.parametrize('path', ['../outside', '/tmp/outside', 'native/../../outside', 'native\\outside', 'native/./model.F06', 'native/sub/model.F06'])
def test_untrusted_paths_never_opened(beam_check, path):
    edit_json(beam_check, 'beam-check.json', lambda x: x['files'].update({path: '0'*64}))
    with pytest.raises(CaseError, match='Unsupported beam payload path'):
        read_beam_run(beam_check)


def test_rehashed_nodal_tampering_still_rejected_against_f06(beam_check):
    edit_json(beam_check, 'native-nodal.json', lambda x: x['displacement_6dof'][-1].__setitem__(1, 1), rehash=True)
    with pytest.raises(CaseError, match='differs from the verified native F06'):
        read_beam_run(beam_check)


@pytest.mark.parametrize('field', ['checks', 'external_work_energy_j'])
def test_recomputed_fields_are_required(beam_check, field):
    def change(data):
        if field == 'checks':data[field]['rotation_relative'] = .9
        else:data[field] = 1234
    edit_json(beam_check, 'beam-check.json', change)
    with pytest.raises(CaseError):
        read_beam_run(beam_check)


def test_rehashed_reference_cannot_change_theory(beam_check):
    edit_json(beam_check, 'reference.json', lambda x: x.update(theory='Euler–Bernoulli'), rehash=True)
    # Update the source manifest hashes too, so the independent math check is exercised.
    report = json.loads((beam_check/'beam-check.json').read_text(encoding='utf-8'))
    edit_json(beam_check, 'manifest.json', lambda x: x['files'].update({'reference.json': report['files']['reference.json']}), rehash=True)
    with pytest.raises(CaseError, match='reference theory'):
        read_beam_run(beam_check)


def test_export_only_folder_is_not_a_native_result(tmp_path):
    folder = export_beam(BeamCantilever(), tmp_path)
    with pytest.raises(CaseError):
        read_beam_run(folder)


def test_missing_and_linked_files_rejected(beam_check, tmp_path):
    path = beam_check/'native-nodal.json'; target = tmp_path/'nodal.json'
    path.rename(target)
    with pytest.raises(CaseError):read_beam_run(beam_check)
    try:
        path.symlink_to(target)
    except OSError:pytest.skip('Symlink creation requires platform privileges')
    with pytest.raises(CaseError):read_beam_run(beam_check)


def test_csv_cannot_modify_run_and_failed_copy_cleans_only_stage(beam_check, tmp_path, monkeypatch):
    with pytest.raises(CaseError):export_beam_csv(beam_check, beam_check/'nodes.csv')
    parent = tmp_path/'copies'; parent.mkdir()
    sentinel = parent/'keep.txt'; sentinel.write_text('keep', encoding='utf-8')
    def broken(*a, **k):raise OSError('copy failed')
    monkeypatch.setattr('anvil.beam_archives._write_payload', broken)
    with pytest.raises(OSError):export_beam_run(beam_check, parent)
    assert list(parent.iterdir()) == [sentinel]


def test_inventory_and_json_limits(beam_check, monkeypatch):
    monkeypatch.setattr('anvil.beam_archives.MAX_WORK_BYTES', 1)
    with pytest.raises(CaseError, match='total read budget'):read_beam_run(beam_check)


def test_solver_free_beam_plot(beam_check):
    from matplotlib.figure import Figure
    from anvil.beam_plotting import draw_beam_run
    loaded = read_beam_run(beam_check)
    figure = Figure()
    ax = draw_beam_run(figure, loaded, deformation_scale=50)
    expected = loaded.beam.nodes_m()+50*np.asarray(loaded.nodal.displacement_6dof)[:, :2]
    np.testing.assert_allclose(np.column_stack((ax.lines[2].get_xdata(), ax.lines[2].get_ydata())), expected)
    with pytest.raises(CaseError):draw_beam_run(figure, loaded, deformation_scale=float('inf'))


def test_tiny_energy_metadata_cannot_be_zeroed(tmp_path, monkeypatch):
    beam = BeamCantilever(transverse_force_n=-1e-8)
    fake_beam_execution(monkeypatch, beam)
    checked = check_mystran_beam(beam, tmp_path, executable=sys.executable)
    assert 0 < checked.report['external_work_energy_j'] < 1e-12
    assert read_beam_run(checked.directory).report['passed']
    edit_json(checked.directory, 'beam-check.json', lambda x: x.update(external_work_energy_j=0))
    with pytest.raises(CaseError, match='external work'):
        read_beam_run(checked.directory)


def test_013_beam_check_reopens_without_migration(beam_check):
    edit_json(beam_check, 'manifest.json', lambda x: x.update(application_version='0.13.0'), rehash=True)
    edit_json(beam_check, 'beam-check.json', lambda x: x.update(application_version='0.13.0'))
    assert read_beam_run(beam_check).report['application_version'] == '0.13.0'
