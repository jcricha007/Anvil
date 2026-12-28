import xml.etree.ElementTree as ET
import numpy as np
import pytest
from test_harmonic_fields import archive
from anvil.harmonic_animation import export_harmonic_cycle
from anvil.harmonic_fields import harmonic_grid


def test_physical_time_roundtrip_and_cli(archive,tmp_path):
    import pyvista as pv
    from anvil.cli import main
    target = export_harmonic_cycle(archive,tmp_path/"cycle.pvd",frequency_index=1,intervals=4)
    entries = ET.parse(target).findall("./Collection/DataSet")
    assert len(entries)==5
    np.testing.assert_allclose([float(e.attrib["timestep"]) for e in entries],np.linspace(0,.01,5))
    for i,e in enumerate(entries):
        relative = e.attrib["file"]
        assert not relative.startswith("/") and ".." not in relative
        g=pv.read(target.parent/relative)
        expected=harmonic_grid(archive,frequency_index=1,phase_rad=i*np.pi/2)
        np.testing.assert_array_equal(g.points,expected.points)
        np.testing.assert_allclose(g["displacement_m"],expected["displacement_m"],atol=1e-20)
        assert g.field_data["native_harmonic_executed"][0]==0
        assert g.field_data["time_s"][0]==pytest.approx(i*.0025)
    # VTK's actual PVD reader verifies portability and time selection.
    reader=pv.get_reader(target)
    np.testing.assert_allclose(reader.time_values,np.linspace(0,.01,5))
    reader.set_active_time_value(.005)
    np.testing.assert_allclose(reader.read()[0]["displacement_m"],harmonic_grid(archive,frequency_index=1,phase_rad=np.pi)["displacement_m"])
    assert main(["export-harmonic-cycle",str(archive),"--output",str(tmp_path/"cli.pvd"),"--intervals","4"])==0


@pytest.mark.parametrize("intervals", [True,3,121,4.5,"8"])
def test_bad_intervals(archive,tmp_path,intervals):
    with pytest.raises(ValueError):
        export_harmonic_cycle(archive,tmp_path/"bad.pvd",intervals=intervals)
    assert not list(tmp_path.glob("harmonic-frames-*"))


def test_guards_and_corrupt_input(archive,tmp_path):
    for output in (archive/"inside.pvd",tmp_path/"bad.vtu"):
        with pytest.raises(ValueError):
            export_harmonic_cycle(archive,output)
    for index in (-1,2,True,.5):
        with pytest.raises(ValueError):
            export_harmonic_cycle(archive,tmp_path/"bad.pvd",frequency_index=index)
    with pytest.raises(ValueError):
        export_harmonic_cycle(archive,tmp_path/"bad.pvd",expected_report={})
    with (archive/"eigen/native/model.dat").open("ab") as f:
        f.write(b"tamper")
    with pytest.raises(ValueError):
        export_harmonic_cycle(archive,tmp_path/"bad.pvd")
    assert not list(tmp_path.glob("harmonic-frames-*"))


def test_failure_cleanup_and_concurrent_writer(archive,tmp_path,monkeypatch):
    import anvil.harmonic_animation as module
    original=module.publish_exclusive
    output=tmp_path/"race.pvd"
    def race(source,target):
        output.write_text("existing user file")
        original(source,target)
    monkeypatch.setattr(module,"publish_exclusive",race)
    with pytest.raises(FileExistsError):
        export_harmonic_cycle(archive,output,intervals=4)
    assert output.read_text()=="existing user file"
    assert not list(tmp_path.glob("harmonic-frames-*"))


def test_resource_budget_and_single_replay(archive,tmp_path,monkeypatch):
    import anvil.harmonic_animation as module
    calls=[]
    original=module.read_harmonic_run
    def read(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(module,"read_harmonic_run",read)
    export_harmonic_cycle(archive,tmp_path/"ok.pvd",intervals=4)
    assert len(calls)==1
    monkeypatch.setattr(module,"MAX_NODE_FRAMES",1)
    with pytest.raises(ValueError,match="node-frame"):
        export_harmonic_cycle(archive,tmp_path/"oversize.pvd",intervals=4)
    monkeypatch.setattr(module,"MAX_NODE_FRAMES",2_000_000)
    monkeypatch.setattr(module,"MAX_SERIES_BYTES",1)
    before=set(tmp_path.glob("harmonic-frames-*"))
    with pytest.raises(ValueError,match="byte budget"):
        export_harmonic_cycle(archive,tmp_path/"large.pvd",intervals=4)
    assert set(tmp_path.glob("harmonic-frames-*"))==before
    assert not (tmp_path/"large.pvd").exists()




def test_envelope_replays_once(archive,monkeypatch):
    import anvil.harmonic_archives as archives
    from anvil.harmonic_envelopes import harmonic_envelope_grid
    original=archives.read_harmonic_run
    calls=[]
    def read(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(archives,"read_harmonic_run",read)
    harmonic_envelope_grid(archive)
    assert len(calls)==1
