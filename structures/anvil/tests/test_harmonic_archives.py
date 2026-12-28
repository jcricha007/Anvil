import csv
import json
import shutil
from pathlib import Path
import numpy as np
import pytest
from anvil.harmonic_archives import create_harmonic_run, read_harmonic_run, export_harmonic_csv
from anvil.harmonic import reconstruct_harmonic
from anvil.cli import main
from test_harmonic import native_request, FIXTURE


@pytest.fixture
def archive(tmp_path):
    return create_harmonic_run(native_request(), FIXTURE, tmp_path / 'harmonic')


def test_portable_archive_reconstructs_after_move(archive, tmp_path):
    target = tmp_path / 'moved'
    shutil.move(str(archive), target)
    loaded = read_harmonic_run(target)
    expected = reconstruct_harmonic(native_request(), FIXTURE)
    for field in ('displacement_m', 'velocity_m_s', 'acceleration_m_s2'):
        np.testing.assert_array_equal(loaded['result'][field], expected[field])
    assert loaded['report']['native_harmonic_executed'] is False
    assert loaded['report']['status'] == 'reconstruction_replayed'
    assert not (target / 'result.json').exists()


@pytest.mark.parametrize('field,value', [('kind','native_harmonic'), ('native_harmonic_executed',True),
    ('request_sha256','0'*64), ('eigen_manifest_sha256','0'*64), ('frequencies_hz',[20,100]),
    ('nodes',0), ('executable_sha256','0'*64)])
def test_reject_report_tampering(archive, field, value):
    path = archive / 'run.json'
    report = json.loads(path.read_text())
    report[field] = value
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match='identity'):
        read_harmonic_run(archive)


def test_reject_changed_request_source_and_snapshot(archive, tmp_path):
    loaded = read_harmonic_run(archive)
    stale = dict(loaded['report'], nodes=0)
    with pytest.raises(ValueError, match='stale'):
        export_harmonic_csv(archive, tmp_path/'stale.csv', expected_report=stale)
    assert not (tmp_path/'stale.csv').exists()
    p = archive/'request.json'
    request = json.loads(p.read_text())
    request['load_factor'] = 2
    p.write_text(json.dumps(request))
    with pytest.raises(ValueError, match='identity'):
        read_harmonic_run(archive)


def test_native_tampering_prevents_output(archive, tmp_path):
    with (archive/'eigen/native/model.dat').open('ab') as f:
        f.write(b'\nchanged')
    with pytest.raises(ValueError):
        export_harmonic_csv(archive,tmp_path/'bad.csv')
    assert not (tmp_path/'bad.csv').exists()


def test_csv_components_units_zero_phase_and_no_overwrite(archive, tmp_path):
    output = export_harmonic_csv(archive, tmp_path/'fields.csv')
    rows = list(csv.DictReader(output.open()))
    loaded = read_harmonic_run(archive)
    assert len(rows) == 2*loaded['report']['nodes']*9
    row = next(r for r in rows if float(r['peak_amplitude']) > 0)
    value = complex(float(row['real']),float(row['imaginary']))
    assert float(row['peak_amplitude']) == pytest.approx(abs(value))
    assert float(row['phase_rad']) == pytest.approx(np.angle(value))
    assert all(r['phase_rad']=='' for r in rows if float(r['peak_amplitude']) == 0)
    before=output.read_bytes()
    with pytest.raises(ValueError):
        export_harmonic_csv(archive,output)
    assert output.read_bytes()==before
    with pytest.raises(ValueError):
        export_harmonic_csv(archive,archive/'fields.csv')


def test_refuse_existing_nested_and_mismatched_destinations(archive,tmp_path):
    r=native_request()
    with pytest.raises(ValueError):
        create_harmonic_run(r,FIXTURE,archive)
    with pytest.raises(ValueError):
        create_harmonic_run(r,FIXTURE,FIXTURE/'nested')
    bad=r.model_copy(update={'density_kg_m3':r.density_kg_m3*2})
    with pytest.raises(ValueError,match='match'):
        create_harmonic_run(bad,FIXTURE,tmp_path/'bad')
    assert not (tmp_path/'bad').exists()
    assert not list(tmp_path.glob('.harmonic-stage-*'))


def test_cli_schema_create_inspect_export(tmp_path,capsys):
    r=native_request()
    source=tmp_path/'request.json'
    source.write_text(r.model_dump_json())
    dest=tmp_path/'cli'
    assert main(['schema','harmonic'])==0
    assert json.loads(capsys.readouterr().out)['title']=='HarmonicRequest'
    assert main(['reconstruct-harmonic',str(source),'--eigen',str(FIXTURE),'--output',str(dest)])==0
    capsys.readouterr()
    assert main(['inspect-harmonic',str(dest)])==0
    assert json.loads(capsys.readouterr().out)['native_harmonic_executed'] is False
    assert main(['export-harmonic-csv',str(dest),'--output',str(tmp_path/'cli.csv')])==0
    assert (tmp_path/'cli.csv').is_file()
    assert main(['reconstruct-harmonic',str(source),'--eigen',str(FIXTURE),'--output',str(dest)])==2


def test_zero_load_archive(tmp_path):
    request=native_request().model_copy(update={'load_factor':0})
    archive=create_harmonic_run(request,FIXTURE,tmp_path/'zero')
    loaded=read_harmonic_run(archive)
    assert np.all(loaded['result']['displacement_m']==0)



def test_cli_mismatched_eigen_returns_error_without_traceback(tmp_path, capsys):
    r=native_request().model_copy(update={'density_kg_m3':1000})
    source=tmp_path/'bad-request.json'
    source.write_text(r.model_dump_json())
    assert main(['reconstruct-harmonic',str(source),'--eigen',str(FIXTURE),'--output',str(tmp_path/'bad')])==2
    error=capsys.readouterr().err
    assert 'match' in error and 'Traceback' not in error


def test_concurrent_destination_is_not_replaced(tmp_path, monkeypatch):
    import anvil.harmonic_archives as module
    target=tmp_path/'concurrent'
    replay=module.read_harmonic_run
    def create_racing_destination(*args, **kwargs):
        result=replay(*args, **kwargs)
        target.mkdir()
        return result
    monkeypatch.setattr(module,'read_harmonic_run',create_racing_destination)
    with pytest.raises(FileExistsError):
        create_harmonic_run(native_request(),FIXTURE,target)
    assert target.is_dir() and not list(target.iterdir())
    assert not list(tmp_path.glob('.harmonic-stage-*'))
