import numpy as np
import pytest

from anvil import fitted_dynamics as dyn, modal_repeat
from test_fitted_modal_test import records, peaks
from test_fitted_program import solved,run


def test_individual_decay():
    loads = [1.] * 101
    history = np.array(list(dyn.history([10.,10.],[.01,.1],.001,loads)))
    assert history[50, 0] > history[50, 1]
    assert history[:, 1] == pytest.approx(np.array(list(dyn.history([10.],.1,.001,loads)))[:,0])
    with pytest.raises(ValueError, match="one damping"):
        dyn.Spectrum(count=2,damping_ratio=.01,modal_damping=[.1],prestress_factor=0.,excitation=[[10.,1.,0.]])


def test_repeat_checks(solved):
    first=records()
    second=dict(first,source="run B",peaks="mode,time_s,amplitude\n"+peaks("one",150.2,.0202))
    cfg=dict(first=first,second=second,max_frequency_change_pct=1.,max_damping_change=.001)
    result=run(solved,"modal_repeat",**cfg)
    assert result["disposition"]=="software check only"
    assert result["modes"][0]["mean_damping_ratio"]==pytest.approx(.0201)
    for k,v in (("peaks",first["peaks"]),("minimum_mac",.7),("fixture","other")):
        with pytest.raises(ValueError):
            modal_repeat.run({},dict(cfg,second=dict(second,**{k:v})),print)
