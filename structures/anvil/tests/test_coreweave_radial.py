import numpy as np
import pytest
from anvil.coreweave_radial import Radial, Distribution
from test_coreweave_surface import SET


def radial(q=100, **changes):
    data = dict(SET, version="coreweave-radial-1", tip_force_n=[0,0,0],
                radial_pa=[[0,q],[SET["arc_m"],q]])
    return dict(data,**changes)


def test_uniform():
    f = Distribution(Radial(**radial()))
    audit = f.audit()
    assert audit["force_n"] == pytest.approx([-.32,0,-.32])
    assert audit["moment_nm"] == pytest.approx([0,.0256,0])
    assert f.loads(SET["arc_m"]/2) == pytest.approx(np.array([-8,.64])*(1-np.sqrt(.5)))
    assert f.cut(SET["arc_m"])[0] == pytest.approx([0,0,0])
    ramp = [[0,10],[SET["arc_m"]/2,15],[SET["arc_m"],20]]
    assert max(Distribution(Radial(**radial(radial_pa=ramp))).audit()["relative_errors"]) < 1e-12


@pytest.mark.parametrize("change", [dict(tip_moment_nm=.01),dict(radial_pa=[[0,1],[.02,1]]),
    dict(radial_pa=[[0,1],[0,2],[SET["arc_m"],1]]),dict(radial_pa=[[0,1,2],[SET["arc_m"],1]]),
    dict(radial_pa=[[0,1],[.03,1],[SET["arc_m"],1]]),dict(pressure={})])
def test_refuse(change):
    with pytest.raises(ValueError):
        Radial(**radial(**change))
