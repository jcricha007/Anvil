"""Manufactured SU2 output through WHISPER export and independent replay."""
import shutil
import pytest

whisper = pytest.importorskip("whisper.pressure_exchange")
import test_pressure_exchange as producer
from anvil.coreweave_analysis import save, replay
from anvil.coreweave_pressure import preview, recheck
from test_coreweave_pressure import two_zone, UNLOADED


MESH = b"""NDIME= 3
NELEM= 1
12 0 1 2 3 4 5 6 7 0
NPOIN= 8
0 0 0 0
.2 0 0 1
.2 .1 0 2
0 .1 0 3
0 0 .1 4
.2 0 .1 5
.2 .1 .1 6
0 .1 .1 7
NMARK= 2
MARKER_TAG= interface
MARKER_ELEMS= 1
9 0 3 2 1
MARKER_TAG= outer
MARKER_ELEMS= 5
9 4 5 6 7
9 0 1 5 4
9 1 2 6 5
9 2 3 7 6
9 3 0 4 7
"""


def bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(producer, "MESH", MESH)
    csv = "Global_Index,x,y,z,Pressure\n0,0,0,0,101335\n1,.2,0,0,101335\n2,.2,.1,0,101335\n3,0,.1,0,101335\n"
    run = producer.source(tmp_path, surface_csv=csv)
    path = tmp_path/"bundle"
    whisper.export_pressure(run, path, marker="interface", reference_pressure_pa=101325)
    return path


def test_export_to_plate(tmp_path, monkeypatch, two_zone):
    path = bundle(tmp_path, monkeypatch)
    raw = two_zone(angles=(0, 0))
    request = dict(case="export", setup=UNLOADED, policy={})
    bound, audit = preview(raw, request, path)
    setup = bound["setup"]
    assert "source/native_case/surface_flow.csv" in setup["pressure_inventory"]
    assert setup["pressure"]["marker"] == "interface"
    assert audit["force_n"] == pytest.approx([0,0,-.2])
    assert recheck(setup) == "unknown"
    assert recheck(setup, path) == "match"
    result = save(raw, bound, tmp_path/"solve")
    assert result["map"]["summary"]["tip_m"][2] == pytest.approx(-.0002)
    packet = path/"pressure.json"
    packet.write_bytes(packet.read_bytes()+b" ")
    assert recheck(setup, path) == "different"
    with pytest.raises(ValueError, match="changed"):
        preview(raw, request, path, audit["source"])
    (path/"source/native_case/surface_flow.csv").write_text("changed")
    with pytest.raises(ValueError):
        recheck(setup, path)
    shutil.rmtree(path)
    assert replay(tmp_path/"solve")["transfer"] == audit
