from types import SimpleNamespace

import numpy as np
import pytest
from anvil import fitted_environment, fitted_thermal_check as check
from anvil.surface_masks import Footprint, check_packet, check_regions


def test_declared_cap():
    packet = dict(points_m=[[0.,0.,0.],[.008,0.,0.],[.008,.014,0.],[0.,.014,0.]],
                  triangles=[[0,1,2],[0,2,3]])
    spec = Footprint(member="Skin", normal="+Z", plane_mm=0, lower_mm=(0,0), upper_mm=(8,14))
    cover = {"Skin": {"points": 6}}
    assert check_packet(packet,spec,cover)["supplied_m2"] == pytest.approx(.000112)
    with pytest.raises(ValueError, match="Overlapping"):
        check_regions({"A":spec,"B":spec}, ["A","B"])
    small = dict(packet, points_m=(np.asarray(packet["points_m"])*.1).tolist())
    with pytest.raises(ValueError, match="Incomplete"):
        check_packet(small,spec,cover)
    assert check_packet(small,spec.model_copy(update=dict(upper_mm=(.8,1.4))),cover)
    with pytest.raises(ValueError, match="Overlapping"):
        check_packet(dict(packet,triangles=[[0,1,2],[0,1,3]]),spec,cover)


@pytest.mark.parametrize("order", [4,10])
def test_mask_full_and_partial(order):
    view = check.slab(order)
    x,t = view["x"],view["cells"]
    other = x.copy()
    other[:,2] += .01
    view["x"] = np.vstack([x,other])
    view["cells"] = np.vstack([t,t+len(x)])
    view["preview"]["data"]["bodies"].append(dict(name="cover",first=len(t),stop=2*len(t)))
    surface = fitted_environment.Surface(member="Slab", normal="+Z", position_mm=10,
                                        ambient_k=300,film_w_m2k=50,emissivity=0)
    cfg = SimpleNamespace(surfaces=[surface],sink_k={})
    with pytest.raises(ValueError, match="Concealed"):
        fitted_environment.surfaces(view,cfg)
    view["x"][len(x):,0] += .005
    (_,N,a), = fitted_environment.surfaces(view,cfg)
    assert sum(a) == pytest.approx(5.e-5)
    assert a@(N@view["x"][:,0])/sum(a) == pytest.approx(.0025)
    assert np.asarray(N.sum(axis=1)).ravel() == pytest.approx(np.ones(len(a)))
