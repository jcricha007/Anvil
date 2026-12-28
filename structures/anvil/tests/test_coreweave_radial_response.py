import os

import numpy as np
import pytest
from test_coreweave_radial import radial
from test_coreweave_surface import SET, curved, skin
from anvil.coreweave_analysis import compute, save, replay


def test_reversal_and_control(curved, tmp_path):
    raw = curved(SET)
    request = dict(case="inward", setup=radial(), policy={})
    result = save(raw,request,tmp_path/"run")
    assert replay(tmp_path/"run") == result
    s = result["map"]["summary"]
    assert s["reaction_n"] == pytest.approx([.32,0,.32])
    assert s["reaction_nm"] == pytest.approx([0,-.0256,0])
    assert s["tip_m"][2] == pytest.approx(-.00018199367,rel=.0001)
    assert s["work_error"] < 1e-4
    reverse = compute(raw,dict(request, setup=radial(-100)))["map"]
    assert reverse["summary"]["energy_j"] == pytest.approx(s["energy_j"])
    np.testing.assert_allclose(reverse["translations_m"], -np.array(result["map"]["translations_m"]))
    a,b = result["map"]["rows"]["1"],reverse["rows"]["1"]
    assert a["ply_id"] == b["ply_id"] and a["face"] == b["face"]
    assert a["stress_pa"] == pytest.approx(-np.asarray(b["stress_pa"]))
    if os.getenv("COREWEAVE_3D_TEST"):
        from oxcart_coreweave.viewport import Workspace, qt
        app = qt.QApplication.instance() or qt.QApplication([])
        view = Workspace(raw, lambda _: None)
        try:
            view.show()
            view.overlay.load(tmp_path/"run")
            view.overlay.mode.setCurrentIndex(1)
            view.overlay.scale.setValue(10)
            app.processEvents()
            assert "radial" in view.plot.renderer.actors
            assert "reference" in view.plot.renderer.actors
        finally:
            view.close()
            app.processEvents()


def test_ramp(curved):
    request = dict(case="ramp", setup=radial(radial_pa=[[0,30],[SET["arc_m"],100]]), policy={})
    assert compute(curved(SET),request)["map"]["summary"]["work_error"] < 1e-4
