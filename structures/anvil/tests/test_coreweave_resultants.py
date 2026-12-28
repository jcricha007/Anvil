import numpy as np
import pytest
from anvil.airframe_shell_models import airframe_shell_case
from anvil.shell_models import G
from anvil.coreweave_resultants import recover_patch


def flat():
    return airframe_shell_case(configuration='curved_skin', nx=1, ny=2, radius_m=0)


def test_signed_resultants_and_section_cut():
    case = flat()
    v = np.zeros((2, 27, 6))
    h = .002
    v[:, :, 0] = 5e6
    v[:, :, 3] = -2e6
    v[:, :, 1] = np.repeat(G, 9)*h/2 * 12*3/h**3
    r = recover_patch(case, v, 'skin', np.eye(3))
    np.testing.assert_allclose(r['values'].reshape(-1, 6),
        np.tile([10000, 0, -4000, 0, 3, 0], (18, 1)), atol=1e-10)
    # Constant traction cut over the 0.2 m width and moment over 0.5 m length.
    assert r['area_weights'].sum() == pytest.approx(.1)
    assert r['values'][0, 0, 0]*.2 == pytest.approx(2000)
    assert r['values'][0, 0, 4]*.5 == pytest.approx(1.5)
    rot = recover_patch(case, v, 'skin', [[0,1,0],[-1,0,0],[0,0,1]])
    np.testing.assert_allclose(rot['values'][0, 0], [0,10000,4000,3,0,0], atol=1e-10)


def test_variation_and_refusals():
    v = np.zeros((2, 27, 6))
    v[1, :, 0] = 1e6
    r = recover_patch(flat(), v, 'skin', np.eye(3))
    assert r['values'][0, 0, 0] == 0 and r['values'][1, 0, 0] == pytest.approx(2000)
    for axes in (np.diag([1,-1,-1]), np.diag([1,1,-1])):
        with pytest.raises(ValueError):
            recover_patch(flat(), v, 'skin', axes)
    with pytest.raises(ValueError, match='flat'):
        recover_patch(airframe_shell_case(nx=1, ny=2), v, 'skin', np.eye(3))
    with pytest.raises(ValueError, match='27'):
        recover_patch(flat(), v[:, :26], 'skin', np.eye(3))
