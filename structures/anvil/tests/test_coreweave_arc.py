import numpy as np
import pytest
from test_coreweave_surface import SET, curved, skin
from anvil.coreweave_analysis import save, replay
from anvil.coreweave_arc import solve, developed
from anvil.coreweave_screen import section_request
from anvil.composite_laminates import laminate_stiffness
from anvil.coreweave_surface import Sector


def test_curved_convergence_and_rotation(curved,tmp_path):
    raw = curved(SET)
    a,_,d,_ = laminate_stiffness(section_request(developed(raw,Sector(**SET)),[0]*6))
    r = .08
    exact = .1/.04*(r*np.pi/(4*a[0,0])+r**3*(3*np.pi/4-2)/d[0,0])
    def tip(p):
        return solve(curved(p),p,'pull')['map']['summary']['tip_m']
    errors = [abs(tip(dict(SET,nx=n))[2]/exact-1) for n in (2,4,8)]
    assert errors[0]>errors[1]>errors[2] and errors[2]<1e-5
    rotated = dict(SET,tangent=[0,0,-1],tip_force_n=[.1,0,0],seam_rad=.4)
    assert tip(rotated)[0]==pytest.approx(tip(SET)[2])
    assert tip(dict(SET,radius_m=1e4))[2]==pytest.approx(.1*SET['arc_m']**3/(3*.04*d[0,0]),rel=1e-5)
    result = save(raw,dict(case='test',setup=SET,policy={}),tmp_path/'arc')
    assert replay(tmp_path/'arc')['map']==result['map']
    assert exact*1e6==pytest.approx(56.88,abs=.01)
