import numpy as np
import pytest
from anvil.coreweave_panel import Panel, constitutive, grid, quadrature, element
from test_coreweave_field import two_zone

P = dict(version='coreweave-flat-1',zones=['A','B'],origin_m=(0,0,0),axis_x=(1,0,0),axis_y=(0,1,0),
         length_m=.2,width_m=.1,nx=2,ny=2,tip_force_n=(0,0,0),tip_moment_nm=0,extension_m=.00002)


def test_patch(two_zone):
    panel = Panel(**P)
    matrices,_,_,owners = constitutive(two_zone(),panel)
    assert owners.count('A')==2
    points = quadrature(.1,.05)
    nodes,cells,_ = grid(panel)
    u = np.array([[2*x+3*y,4*y,-x*x/2-2*y*y-3*x*y,-x-3*y,-4*y-3*x,-3]
                  for x,y,z in nodes[cells[0]]]).ravel()
    for b,_,_,_ in points:
        np.testing.assert_allclose(b@u,[2,4,3,1,4,6],atol=1e-11)
    stiffness = element(matrices['A'],points)
    assert np.linalg.matrix_rank(stiffness)==18
    with pytest.raises(ValueError,match='Remesh'):
        constitutive(two_zone(split=60),panel)


def test_reversed_stack(two_zone):
    from oxcart_coreweave.geometry_project import decode_project, encode_project
    project = decode_project(two_zone())
    plies = project.layups['A']['plies']
    plies[0]['angle_deg'] = 45.
    def matrix():
        return constitutive(encode_project(project),Panel(**P))[0]['A']
    forward = matrix()
    plies.reverse()
    backward = matrix()
    assert abs(forward[0,3])>1
    np.testing.assert_allclose(forward[:3,3:],-backward[:3,3:],atol=1e-9)
