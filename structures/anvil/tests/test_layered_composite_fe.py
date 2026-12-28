"""Layered solid contracts, exact tensor replay, native evidence and modal lifecycle."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import numpy as np
import pytest
from anvil.layered_composite_models import (Orthotropic3D,LayeredCompositeCase,compliance,example_case,
    layered_mesh,layered_loads,validate_layered_composite_document,default_layered_composite_document,case_from_layered_composite_document)
from anvil.layered_composite_native import (layered_composite_result,render_layered_composite_deck,
    solve_layered_composite,read_layered_composite_run,shape20,tensor)
from anvil.shell_models import G,W


def exact_patch():
    data=example_case().model_dump(mode='json');data.update(nx=1,ny=1,tip_force_n=[10,0,0])
    data['materials']['verification'].update(E1=70e9,E2=70e9,E3=70e9,G12=35e9,G13=35e9,G23=35e9,nu12=0,nu13=0,nu23=0)
    data['plies']=data['plies'][:2]
    a=np.sqrt(.5)
    for p in data['plies']:p.update(axis_1=[a,a,0],axis_2=[-a,a,0])
    case=LayeredCompositeCase.model_validate(data);mesh=layered_mesh(case);x=mesh['nodes'];cells=mesh['cells']
    stress=10/(case.width_m*sum(p.thickness_m for p in case.plies));strain=stress/70e9
    u=x*np.array([strain,0,0]);internal=np.zeros_like(x)
    for k,t in enumerate(G):
        for j,s in enumerate(G):
            for i,r in enumerate(G):
                _,dn=shape20((r,s,t));jac=np.einsum('eni,nj->eij',x[cells],dn);grad=np.einsum('nj,eji->eni',dn,np.linalg.inv(jac))
                f=grad*np.array([stress,0,0])*np.linalg.det(jac)[:,None,None]*W[i]*W[j]*W[k]
                np.add.at(internal,cells.ravel(),f.reshape(-1,3))
    native=dict(coordinates=x.copy(),elements=cells.copy(),DISP=u.copy(),FORC=internal.copy(),u=u.copy(),f=internal.copy(),
        stress=np.tile([stress,0,0,0,0,0],(len(cells),27,1)),strain=np.tile([strain,0,0,0,0,0],(len(cells),27,1)),
        energy=np.full((len(cells),27,1),stress*strain/2))
    return case,native


def test_complete_three_dimensional_properties_and_stability_required():
    card=example_case().materials['verification'].model_dump()
    for missing in ('E3','G13','G23','nu13','nu23','source'):
        bad=dict(card);del bad[missing]
        with pytest.raises(ValueError):Orthotropic3D.model_validate(bad)
    card.update(E1=1e9,E2=1e9,E3=1e9,nu12=.8,nu13=.8,nu23=.8)
    with pytest.raises(ValueError,match='positive definite'):Orthotropic3D.model_validate(card)


def test_shared_interface_nodes_and_consistent_surface_resultants():
    case=example_case();mesh=layered_mesh(case);x=mesh['nodes'];cells=mesh['cells'];owner=mesh['element_ply']
    for p in range(len(case.plies)-1):
        lower=set(cells[owner==p][:,[4,5,6,7,12,13,14,15]].ravel())
        upper=set(cells[owner==p+1][:,[0,1,2,3,8,9,10,11]].ravel())
        assert lower==upper
    case.top_pressure_pa=7
    loads=layered_loads(case,mesh);tip=np.array(case.tip_force_n);pressure=np.array([0,0,-7*case.length_m*case.width_m])
    np.testing.assert_allclose(loads.sum(axis=0),tip+pressure,atol=1e-13)
    expected=np.cross([case.length_m,case.width_m/2,0],tip)+np.cross([case.length_m/2,case.width_m/2,0],pressure)
    np.testing.assert_allclose(np.cross(x,loads).sum(axis=0),expected,atol=1e-13)
    assert (loads[:,2]>0).any()


@pytest.mark.parametrize('change',['missing_frame','tilted_frame','unbound_material','mesh_budget','overflow','zero_load'])
def test_invalid_layered_inputs(change):
    data=example_case().model_dump(mode='json')
    if change=='missing_frame':del data['plies'][0]['axis_1']
    if change=='tilted_frame':data['plies'][0]['axis_2']=[0,0,1]
    if change=='unbound_material':data['plies'][0]['material_id']='unknown'
    if change=='mesh_budget':data.update(nx=100,ny=40)
    if change=='overflow':data['length_m']=1e200
    if change=='zero_load':data['tip_force_n']=[0,0,0]
    with pytest.raises(ValueError):LayeredCompositeCase.model_validate(data)


def test_exact_layered_membrane_and_engineering_shear_replay():
    case,native=exact_patch();result=layered_composite_result(case,native)
    assert result['passed'],result['checks']
    s=np.array(result['ip_stress_local_pa']);e=np.array(result['ip_strain_local'])
    assert s[0,0,3]==pytest.approx(-62500.)
    np.testing.assert_allclose(s[0,0],np.linalg.inv(compliance(case.materials['verification']))@(e[0,0]*[1,1,1,2,2,2]),atol=1e-8)
    assert result['strain_energy_j']==pytest.approx(.5*10**2*case.length_m/(70e9*case.width_m*.002))
    assert result['element_ply']==[0,1]
    assert '*STATIC,SOLVER=SPOOLES' in render_layered_composite_deck(case)


@pytest.mark.parametrize('field',['stress','strain','energy','u','f','DISP','FORC'])
def test_corrupted_native_tensor_or_equilibrium_fails(field):
    case,native=exact_patch();native[field].flat[0]+=max(float(abs(native[field]).max())*.1,.001)
    assert not layered_composite_result(case,native)['passed']


def test_rehashed_geometry_and_wrong_ply_stiffness_cannot_pass():
    case,native=exact_patch();native['coordinates'][0,2]+=.00001
    with pytest.raises(RuntimeError,match='geometry'):layered_composite_result(case,native)
    case,native=exact_patch();case.materials['verification'].G12*=2
    result=layered_composite_result(case,native)
    assert not result['passed'] and result['checks']['constitutive_relative']>.01


def test_local_rigid_rotation_is_gated_even_with_small_principal_strain():
    case,native=exact_patch();x=native['coordinates'];rotation=.02
    native['u']+=np.column_stack((np.zeros(len(x)),-rotation*x[:,2],rotation*x[:,1]))
    native['DISP']=native['u'].copy()
    result=layered_composite_result(case,native)
    assert result['checks']['maximum_principal_strain']<.01
    assert result['checks']['maximum_infinitesimal_rotation_rad']==pytest.approx(rotation)
    assert not result['passed']


def test_reparse_ancestor_rejected_before_archive_reads(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from anvil.layered_composite_native import _ordinary
    child=tmp_path/'source';child.mkdir();original=Path.lstat
    def metadata(path,*args,**kwargs):
        if path==tmp_path:return SimpleNamespace(st_file_attributes=0x400,st_mode=0)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'lstat',metadata)
    with pytest.raises(ValueError,match='reparse'):_ordinary(child)


def test_bounded_draft_preserves_incomplete_json():
    value=default_layered_composite_document();value['request_json']='{"plies": ['
    assert validate_layered_composite_document(value)==value
    with pytest.raises(ValueError):case_from_layered_composite_document(value)
    value['request_json']='x'*32769
    with pytest.raises(ValueError):validate_layered_composite_document(value)


def test_native_layered_bending_and_rehashed_result_rejected(tmp_path):
    if os.environ.get('ANVIL_LAYERED_COMPOSITE_NATIVE_TEST')!='1':pytest.skip('Enable native layered FE acceptance explicitly.')
    run=solve_layered_composite(example_case(),tmp_path,executable=os.environ.get('ANVIL_CALCULIX_EXECUTABLE'))
    result=read_layered_composite_run(run)['result'];assert result['passed'] and len(result['ply_review'])==4
    path=run/'result.json';result['ip_stress_local_pa'][0][0][0]*=2;path.write_text(json.dumps(result))
    from anvil.mystran_native import _hash
    report=json.loads((run/'run.json').read_text());report['files']['result.json']=_hash(path);(run/'run.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match='independently replay'):read_layered_composite_run(run)


def test_qt_layered_author_run_replay_and_cancel(tmp_path):
    pytest.importorskip('PySide6');pytest.importorskip('pyvistaqt')
    result=subprocess.run([sys.executable,str(Path(__file__).with_name('qt_layered_composite_acceptance.py')),str(tmp_path)],
        env=dict(os.environ,QT_QPA_PLATFORM='windows' if sys.platform=='win32' else 'offscreen'),capture_output=True,text=True,timeout=90)
    assert result.returncode==0,result.stdout+result.stderr
    assert (tmp_path/'layered-composite-ui-passed.txt').read_text()=='passed'
