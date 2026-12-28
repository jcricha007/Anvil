import numpy as np
import pytest
from anvil.coreweave_analysis import save,replay
from anvil.coreweave_sandwich_panel import solve
from test_coreweave_sandwich_zone import sandwich, SETUP


@pytest.mark.parametrize('angle',[0,90])
@pytest.mark.parametrize('t',[8,12])
def test_strip_and_refinement(sandwich,angle,t):
    raw = sandwich(t)
    result = solve(raw,dict(SETUP,nx=64,ribbon_deg=angle),'three point')
    s = result['map']['summary']
    assert s['face_mm']==pytest.approx(s['closed_bending_mm'],rel=.0003)
    assert s['core_mm']==pytest.approx(s['closed_shear_mm'],rel=1e-6)
    assert s['midspan_mm']==pytest.approx(s['refined_strip_mm'],rel=.0003)
    assert s['platen_m']==pytest.approx(t*.001*1e5/450e6)
    assert s['reactions_n']==pytest.approx([-50,-50])
    if angle==0 and t==12:
        assert s['face_mm']==pytest.approx(.04635,rel=.001)
        assert s['core_mm']==pytest.approx(.08102,rel=.001)
    assert abs(result['stations'][0]['core_xy_pa'][0])*.04*t*.001==pytest.approx(50,rel=1e-5)


def test_plate(sandwich,tmp_path):
    raw = sandwich()
    values = []
    for n in (8,16,32):
        config = dict(SETUP,mode='plate',nx=n,ny=n//8,ribbon_deg=30)
        result = solve(raw,config,'load')
        values.append(result['map']['summary']['midspan_mm'])
        assert len(result['stations'][0]['faces'])==40
    assert values[-1]==pytest.approx(values[-2],rel=.01)
    request = dict(setup=dict(config,nx=8,ny=2),case='load',policy={})
    folder = tmp_path/'plate'
    a = save(raw,request,folder)
    assert a['map']==replay(folder)['map']
    (folder/'view.cwmap').write_bytes(b'{}')
    with pytest.raises(ValueError,match='Changed panel view'):
        replay(folder)
    with pytest.raises(ValueError,match='face samples'):
        solve(raw,dict(config,nx=80,ny=30),'large')
