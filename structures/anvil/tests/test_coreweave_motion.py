import numpy as np
import pytest
from test_coreweave_surface import SET, curved, skin
from anvil.coreweave_analysis import save
from anvil.coreweave_arc import solve
from oxcart_coreweave.geometry_project import decode_project
from oxcart_coreweave.workspace_mesh import Panel


def test_arc_motion(curved,tmp_path):
    raw = curved(SET)
    setup = dict(SET,version="coreweave-sector-2")
    result = save(raw,dict(case="arc",setup=setup,policy={}),tmp_path/"arc")
    panel = Panel.load(decode_project(raw),tmp_path/"arc")
    u = np.array(panel.report["translations_m"]).reshape(9,3,3)
    assert not u[0].any()
    assert u[-1,0,2]*1e6 == pytest.approx(56.88,abs=.01)
    assert panel.report["summary"]["mass_kg"] > 0
    assert "translations_m" not in solve(raw,SET,"arc")["map"]
    # Mid-arc motion from an independent cut at half length with the same free-end actions.
    half = dict(SET,arc_m=SET["arc_m"]/2,nx=4,tip_moment_nm=-.1*.08*(1-np.sqrt(.5)))
    np.testing.assert_allclose(u[4,0],solve(curved(half),half,"cut")["map"]["summary"]["tip_m"],atol=1e-12)
    result["map"]["translations_m"].pop()
    with pytest.raises(ValueError,match="Incomplete"):
        Panel.from_result(decode_project(raw),dict(case="arc",setup=setup),result)
