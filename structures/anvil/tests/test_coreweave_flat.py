import os
import shutil
import pytest
import numpy as np
from anvil.coreweave_analysis import save,compare,replay
from anvil.coreweave_flat import solve
from test_coreweave_panel import P
from test_coreweave_field import two_zone


def test_swap_and_relocation(two_zone,tmp_path):
    paths = [tmp_path/'a',tmp_path/'b']
    for path,angles in zip(paths,[(0,90),(90,0)]):
        save(two_zone(angles=angles),dict(case='pull',setup=P,policy={}),path)
    moved = tmp_path/'moved'
    shutil.copytree(paths[0],moved)
    a,b = compare([moved,paths[1]])
    assert a['split_n']['A']/a['split_n']['B']==pytest.approx(12)
    assert b['split_n']['A']/b['split_n']['B']==pytest.approx(1/12)
    assert a['energy_j']==pytest.approx(b['energy_j'])
    (moved/'result.json').write_bytes(b'{}')
    with pytest.raises(ValueError):
        replay(moved)


def test_moment_and_refinement(two_zone):
    raw = two_zone(angles=(0,0))
    for n in (2,4,8):
        p = dict(P,nx=n,extension_m=None,tip_moment_nm=.001)
        summary = solve(raw,p,'bend')['map']['summary']
        assert summary['tip_m'][2]==pytest.approx(-.001*.2**2/(2*120e9*.1*.001**3/12),rel=1e-5)
        assert max(summary['checks'].values())<1e-4


@pytest.mark.skipif(not os.getenv('ANVIL_CALCULIX_EXECUTABLE'),reason='Needs CCX 2.23')
def test_thin_limit(two_zone,tmp_path):
    from oxcart_coreweave.geometry_project import decode_project,encode_project
    from anvil.coreweave_coupon import preflight
    from anvil.layered_composite_native import solve_layered_composite,read_layered_composite_run
    raw = two_zone(angles=(0,0))
    report = solve(raw,dict(P,extension_m=None,tip_force_n=(10,0,0)),'pull')
    model = decode_project(raw)
    for ply in model.layups['A']['plies']:
        ply['material'].update(e3_pa=10e9,g13_pa=4e9,g23_pa=4e9,nu13=0.,nu23=0.)
    case,_ = preflight(encode_project(model),'A',dict(representative=True,length_m=.2,width_m=.1,
                          nx=4,ny=2,through=1,tip_force_n=(10,0,0),top_pressure_pa=0))
    folder = solve_layered_composite(case,tmp_path,executable=os.environ['ANVIL_CALCULIX_EXECUTABLE'])
    solid = read_layered_composite_run(folder)['result']
    assert report['map']['summary']['energy_j']==pytest.approx(solid['strain_energy_j'],rel=.02)
    axial = np.asarray(solid['ip_stress_local_pa'])[1,:,0].mean()
    assert report['field']['rows'][0]['loads'][0]/.001 == pytest.approx(axial,rel=.02)


def test_frame_rotation_and_global_staleness(two_zone):
    from dataclasses import replace
    from oxcart_coreweave.geometry_project import decode_project, encode_project
    raw = two_zone(angles=(0,0))
    setup = dict(P,extension_m=None,tip_force_n=(0,0,.01))
    reference = solve(raw,setup,'bend')['map']
    project = decode_project(raw)
    faces = tuple(replace(f,points_mm=tuple((z,y,-x) for x,y,z in f.points_mm))
                  for f in project.preview.faces)
    project.preview = replace(project.preview,faces=faces)
    for axes in project.frames.values():
        axes.update(x=[0,0,-1],z=[1,0,0])
    rotated = solve(encode_project(project),dict(setup,axis_x=(0,0,-1),tip_force_n=(.01,0,0)),'bend')['map']
    np.testing.assert_allclose(rotated['summary']['tip_m'][0],reference['summary']['tip_m'][2],rtol=1e-8)
    changed = solve(two_zone(angles=(0,90)),setup,'bend')['map']
    assert reference['cases']['bend']['stacks'] != changed['cases']['bend']['stacks']
