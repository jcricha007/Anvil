"""Physics and portable VTU checks for common-phase harmonic spatial export."""
import numpy as np
import pytest
from anvil.harmonic import physical_field
from anvil.harmonic_archives import create_harmonic_run, read_harmonic_run
from anvil.harmonic_fields import harmonic_grid, export_harmonic_vtu
from test_harmonic import native_request, FIXTURE


@pytest.fixture
def archive(tmp_path):
    pytest.importorskip('pyvista')
    return create_harmonic_run(native_request(), FIXTURE, tmp_path/'harmonic')


@pytest.mark.parametrize('phase', [0., np.pi/2, np.pi, 2*np.pi, -0.73])
def test_common_phase_physical_fields_and_reference_mesh(archive, phase):
    loaded=read_harmonic_run(archive)
    grid=harmonic_grid(archive, frequency_index=1, phase_rad=phase)
    np.testing.assert_array_equal(grid.points, loaded['request'].case.mesh.nodes)
    for name in ('displacement_m','velocity_m_s','acceleration_m_s2'):
        expected=physical_field(loaded['result'][name][1], phase)
        np.testing.assert_allclose(grid[name],expected,rtol=1e-14,atol=0)
        np.testing.assert_allclose(grid[name+'_magnitude_at_phase'], np.linalg.norm(expected,axis=1),rtol=1e-14)
    assert grid.field_data['frequency_hz'][0]==100
    assert grid.field_data['native_harmonic_executed'][0]==0
    assert not any('stress' in name for name in grid.array_names)


@pytest.mark.parametrize('index', [-1,2,0.0,True,'0'])
def test_invalid_index(archive,index):
    with pytest.raises(ValueError,match='index'):
        harmonic_grid(archive,frequency_index=index)


@pytest.mark.parametrize('phase', [np.nan,np.inf,1j,[0.],True,'0'])
def test_invalid_phase(archive,phase):
    with pytest.raises(ValueError,match='phase'):
        harmonic_grid(archive,phase_rad=phase)


def test_vtu_roundtrip_and_output_guards(archive,tmp_path):
    import pyvista as pv
    target=export_harmonic_vtu(archive,tmp_path/'fields.vtu',frequency_index=1,phase_rad=.37)
    restored=pv.read(target)
    expected=harmonic_grid(archive,frequency_index=1,phase_rad=.37)
    np.testing.assert_array_equal(restored.points,expected.points)
    np.testing.assert_array_equal(restored.cells,expected.cells)
    for name in expected.point_data:
        np.testing.assert_array_equal(restored[name],expected[name])
    assert restored.field_data['request_sha256'][0]==expected.field_data['request_sha256'][0]
    assert restored.field_data['eigen_manifest_sha256'][0]==expected.field_data['eigen_manifest_sha256'][0]
    assert restored.field_data['forcing_phase_rad'][0]==.37
    before=target.read_bytes()
    for output in (target, archive/'nested.vtu',tmp_path/'wrong.csv'):
        with pytest.raises(ValueError):
            export_harmonic_vtu(archive,output)
    assert target.read_bytes()==before


def test_stale_and_corrupt_evidence_never_exports(archive,tmp_path):
    output=tmp_path/'bad.vtu'
    with pytest.raises(ValueError,match='stale'):
        export_harmonic_vtu(archive,output,expected_report={})
    assert not output.exists()
    with (archive/'eigen/native/model.dat').open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError):
        export_harmonic_vtu(archive,output)
    assert not output.exists()


def test_concurrent_output_is_preserved(archive,tmp_path,monkeypatch):
    import anvil.harmonic_fields as module
    original=module.publish_exclusive
    output=tmp_path/'race.vtu'
    def race(source,target):
        output.write_bytes(b'concurrent user file')
        original(source,target)
    monkeypatch.setattr(module,'publish_exclusive',race)
    with pytest.raises(FileExistsError):
        export_harmonic_vtu(archive,output)
    assert output.read_bytes()==b'concurrent user file'
    assert not list(tmp_path.glob('.harmonic-field-*'))

def test_cli_export_and_invalid_phase(archive,tmp_path,capsys):
    from anvil.cli import main
    target=tmp_path/'cli.vtu'
    assert main(['export-harmonic-vtu',str(archive),'--output',str(target),'--frequency-index','1','--phase-rad','1.5'])==0
    assert target.is_file()
    assert main(['export-harmonic-vtu',str(archive),'--output',str(tmp_path/'invalid.vtu'),'--phase-rad','nan'])==2
    assert not (tmp_path/'invalid.vtu').exists()
    assert 'Traceback' not in capsys.readouterr().err
