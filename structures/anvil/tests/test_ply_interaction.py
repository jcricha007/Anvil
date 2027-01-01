import numpy as np
import pytest
from anvil.fitted_damage import Limits, Fatigue, interaction, vertices, failure, accumulation
from test_layer_moments import quadratic
from test_fitted_solvers import zone
from test_fitted_evidence import LIMITS, history


@pytest.mark.parametrize("stress", [[100,0,0],[-20,0,0],[0,15,0],[0,-30,0],[0,0,-10],[0,0,10]])
def test_intercepts(stress):
    limits = Limits(**LIMITS, f12_normalized=-.3)
    _,row = interaction(np.array([[0,0,0],stress]),limits,1.)
    assert row["index"] == pytest.approx(1.)
    assert row["margin"] == pytest.approx(0.)


def test_interaction():
    limits = Limits(**LIMITS, f12_normalized=0.)
    _,row = interaction(np.array([[100.,15.,0.]]),limits,1.)
    assert row["index"] == pytest.approx(2.)
    assert row["margin"] < 0
    with pytest.raises(ValueError):
        Limits(**LIMITS, f12_normalized=1.)


def test_cut_vertices():
    h = np.array([[0.,0.,0.,1.]])
    ids,b = vertices(h,.25,.5)
    assert len(ids)==6 and np.allclose(b.sum(1),1)
    assert sorted((b@h[0]).tolist())==[.25]*3+[.5]*3


def test_quadratic_plies(quadratic):
    settings=dict(sections={"A":zone()},limits=[dict(LIMITS,f12_normalized=-.2)],factor=1.)
    result=failure(quadratic,settings,print)["bindings"]["A"]
    assert len(result["plies"])==2 and result["utilization"]>0
    assert all(len(p["point_mm"])==3 and p["mode"]=="Tsai-Wu" for p in result["plies"].values())


def test_fatigue_bounds():
    cfg=Fatigue(**history(),lower_cycles=[5.e6,500])
    assert accumulation(.1,cfg)["upper_damage"]==pytest.approx(.2)
    for lower in ([1.e8,500],[1000],[200,300]):
        with pytest.raises(ValueError):
            Fatigue(**history(),lower_cycles=lower)
