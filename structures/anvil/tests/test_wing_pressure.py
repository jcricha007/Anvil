"""Manufactured fluid cap on a different grid over the full synthetic wing skin."""
import pytest

pytest.importorskip("scipy")
pytest.importorskip("gmsh")
pytest.importorskip("whisper.pressure_exchange")

import test_pressure_exchange as producer
from anvil import fitted_study, wing_fixture, wing_reference
from anvil.fitted_pressure_review import run

CAP = b"""NDIME= 3
NELEM= 2
10 0 1 2 4 0
10 0 2 3 4 1
NPOIN= 5
-0.004 0 0.004 0
0.004 0 0.004 1
0.004 0.014 0.004 2
-0.004 0.014 0.004 3
0 0.007 0.010 4
NMARK= 2
MARKER_TAG= interface
MARKER_ELEMS= 2
5 0 2 1
5 0 3 2
MARKER_TAG= outer
MARKER_ELEMS= 4
5 0 1 4
5 1 2 4
5 2 3 4
5 3 0 4
"""


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
@pytest.mark.parametrize("sign", [1, -1])
def test_wing_transfer(tmp_path, monkeypatch, order, sign):
    monkeypatch.setattr(producer, "MESH", CAP)
    p, q = 101325+1000*sign, 101325+2000*sign
    source = producer.source(tmp_path, surface_csv=(
        f"Global_Index,x,y,z,Pressure\n0,-.004,0,.004,{p}\n1,.004,0,.004,{p}\n"
        f"2,.004,.014,.004,{q}\n3,-.004,.014,.004,{q}\n"))
    kit = tmp_path/"kit"
    settings = wing_reference.reference(wing_fixture.kit(kit), "shear", order, 1)
    settings.update(flight=dict(markers=["interface"], reference_pa=101325., targets=["Skin"]))
    monkeypatch.setattr(fitted_study, "generate", wing_fixture.mesh)
    path, pin = fitted_study.prepare(kit, settings, tmp_path/"case", pressure_source=source)
    source.rename(tmp_path/"offline")
    view = fitted_study.study(path, solve_pin=pin, include_operators=True)
    result = run(view, {}, lambda _: None)
    # Integrate p(y) and y*p(y) over the 8 by 14 mm top face, with normal +Z.
    load = -sign*.008*.014*1500
    moment = -sign*.008*.014**2*(1000/2+1000/3)
    marker = result["markers"][0]
    assert marker["coverage"]["Skin"]["area_m2"] == pytest.approx(.008*.014)
    assert max(marker["relative_errors"].values()) < 1.e-9
    assert max(result["relative_errors"].values()) < 1.e-7
    for target in (marker["source"], marker["mapped"], result["pressure"]["applied"]):
        assert target["force_n"] == pytest.approx([0., 0., load], abs=1.e-9)
        assert target["moment_nm"] == pytest.approx([moment, 0., 0.], abs=1.e-10)
    reaction = result["combined"]["reaction"]
    assert reaction["force_n"] == pytest.approx([0., 0., -1.-load], abs=1.e-7)
    assert reaction["moment_nm"] == pytest.approx([-.013-moment, 0., 0.], abs=1.e-9)
