"""Shell topology, consistent loading and independent equilibrium/patch checks."""
from copy import deepcopy
import json
import os
from pathlib import Path
import numpy as np
import pytest
from anvil.shell_models import (ShellCase,panel_case,shell_loads,shape8,SHELL_DRAFT_DEFAULTS,
                               validate_shell_document,case_from_shell_document)
from anvil.shell_native import shape20,NATURAL,shell_result,render_shell_deck,read_shell_run,solve_shell


def test_interpolation_partition_and_linear_reproduction():
    for point in [(-.41,.23,.12),(.32,-.71,-.22),(0,0,0)]:
        n,d=shape20(point)
        assert n.sum()==pytest.approx(1.)
        np.testing.assert_allclose(d.sum(axis=0),0,atol=1e-15)
        np.testing.assert_allclose(n@NATURAL,point,atol=1e-15)
        np.testing.assert_allclose(NATURAL.T@d,np.eye(3),atol=1e-15)
    for i,point in enumerate(NATURAL):
        expected=np.zeros(20); expected[i]=1
        np.testing.assert_allclose(shape20(point)[0],expected,atol=1e-15)


def test_quadratic_consistent_pressure_in_any_orientation():
    case=panel_case(length_m=2,width_m=1,thickness_m=.01,nx=2,ny=2,origin=(.2,.3,.4),
        axis_x=(0,1,0),axis_y=(0,0,1),tip_force_n=(0,0,0),pressure_pa=7)
    loads=shell_loads(case)
    np.testing.assert_allclose(loads.sum(axis=0),[-14,0,0],atol=1e-13)
    np.testing.assert_allclose(np.cross(np.asarray(case.nodes),loads).sum(axis=0),np.cross([.2,1.3,.9],[-14,0,0]),atol=1e-13)
    assert (loads[:,0]>0).any()  # Negative corner shape-function integrals are retained.


@pytest.mark.parametrize('change',['unused','duplicate','corner_mid','reversed','curved','midside','disconnected','clamp','thickness','overflow'])
def test_bad_shell_geometry_refused(change):
    data=panel_case(nx=2,ny=1).model_dump(mode='json')
    if change=='unused': data['nodes'].append([9,9,9])
    if change=='duplicate': data['nodes'][1]=data['nodes'][0]
    if change=='corner_mid': data['quads'][1][0]=data['quads'][0][4]
    if change=='reversed': data['quads'][1]=[data['quads'][1][j] for j in (0,3,2,1,7,6,5,4)]
    if change=='curved': data['nodes'][0][2]=.001
    if change=='midside': data['nodes'][data['quads'][0][4]][0]+=.001
    if change=='disconnected': data['quads'].pop()
    if change=='clamp': data['clamped_nodes'].append(data['clamped_nodes'][0])
    if change=='thickness': data['thickness_m']=1
    if change=='overflow':
        data['nodes']=(np.asarray(data['nodes'])*1e200).tolist(); data['thickness_m']*=1e200
    with pytest.raises(ValueError): ShellCase.model_validate(data)


def test_draft_preserves_incomplete_edits_but_cannot_solve_them():
    draft=dict(format='anvil-shell-draft',version=1,fields=SHELL_DRAFT_DEFAULTS.copy())
    draft['fields']['thickness']='.'
    assert validate_shell_document(draft)==draft
    with pytest.raises(ValueError): case_from_shell_document(draft)
    draft['fields']['new']='not a known input'
    with pytest.raises(ValueError): validate_shell_document(draft)


def tension_patch():
    case=panel_case(length_m=.5,width_m=.1,thickness_m=.002,nx=1,ny=1,
        material={'young_modulus_pa':7e10,'poisson_ratio':0},tip_force_n=(100,0,0))
    coordinates=(NATURAL+1)*[.25,.05,.001]-[0,0,.001]
    strain=100/(.1*.002*7e10); stress=7e10*strain
    u=coordinates*[strain,0,0]
    force=np.zeros((20,3))
    for i,(r,s,t) in enumerate(NATURAL):
        if abs(r)==1:
            # Exact constant traction integrated on an eight-node quadratic face.
            force[i,0]=r*100*(-1/12 if abs(s)==abs(t)==1 else 1/3)
    original_u=np.asarray(case.nodes)*[strain,0,0]
    original_force=shell_loads(case)
    for node in case.clamped_nodes:
        y=case.nodes[node][1]
        original_force[node,0]=-100*(4/6 if y==.05 else 1/6)
    return case,dict(coordinates=coordinates,elements=np.arange(20).reshape(1,20),DISP=u,FORC=force,
        u=original_u,f=original_force,stress=np.tile([stress,0,0,0,0,0],(1,27,1)),
        strain=np.tile([strain,0,0,0,0,0],(1,27,1)),energy=np.full((1,27,1),stress*strain/2))


def test_exact_membrane_patch_independent_balance_and_energy():
    case,native=tension_patch(); result=shell_result(case,native)
    assert result['passed'],result['checks']
    assert max(result['checks'][key] for key in result['checks'] if key not in ('small_displacement_ratio','maximum_principal_strain')) < 1e-12
    assert result['strain_energy_j']==pytest.approx(.5*100*100*.5/(7e10*.1*.002))
    assert result['element_peak_von_mises_pa']==pytest.approx([500000])
    assert '*ELEMENT,TYPE=S8' in render_shell_deck(case)
    assert 'OUTPUT=3D' in render_shell_deck(case)


@pytest.mark.parametrize('field',['stress','strain','energy','u','f','DISP','FORC'])
def test_tampered_native_physics_do_not_pass(field):
    case,native=tension_patch()
    native[field]=native[field].copy()
    native[field].flat[0]+=max(float(np.max(np.abs(native[field])))*.1, .001)
    result=shell_result(case,native)
    assert not result['passed'],result['checks']


def test_rehashed_expanded_geometry_still_must_match_case():
    case,native=tension_patch(); native['coordinates'][0,2]+=.0001
    with pytest.raises(RuntimeError): shell_result(case,native)


def test_unloaded_free_displacement_cannot_diverge_from_expansion():
    case,native=tension_patch()
    node=next(i for i in range(len(case.nodes)) if i not in case.clamped_nodes and not any(f.node==i for f in case.forces))
    native['u'][node,1]=.001  # Orthogonal to the load: energy/work alone cannot detect this.
    result=shell_result(case,native)
    assert not result['passed']
    assert result['checks']['original_displacement_relative']>1e-4


def test_large_strain_is_not_accepted_as_linear_shell_evidence():
    case,native=tension_patch()
    factor=10000
    for force in case.forces: force.force_n=tuple(factor*x for x in force.force_n)
    for name in ('stress','strain','u','f','DISP','FORC'): native[name]*=factor
    native['energy']*=factor*factor
    result=shell_result(case,native)
    assert not result['passed']
    assert result['checks']['maximum_principal_strain']>result['limits']['maximum_principal_strain']


@pytest.mark.parametrize('poisson',[0.,.3])
def test_shell_native_bending_and_archive_tamper(tmp_path,poisson):
    if os.environ.get('ANVIL_SHELL_NATIVE_TEST')!='1': pytest.skip('Enable ANVIL_SHELL_NATIVE_TEST for CalculiX acceptance.')
    case=panel_case(nx=8,ny=2,material={'young_modulus_pa':7e10,'poisson_ratio':poisson})
    run=solve_shell(case,tmp_path,executable=os.environ.get('ANVIL_CALCULIX_EXECUTABLE'))
    loaded=read_shell_run(run)
    tip=np.isclose(np.asarray(case.nodes)[:,0],.5)
    actual=np.mean(np.asarray(loaded['result']['displacement_m'])[tip,2])
    exact=-.1*.5**3/(3*7e10*(.1*.002**3/12))
    if poisson==0: assert abs(actual/exact-1)<.01
    # Rehashing derived output cannot waive replay against the native evidence.
    path=run/'result.json'; data=json.loads(path.read_text()); data['displacement_m'][0][0]=1; path.write_text(json.dumps(data))
    from anvil.mystran_native import _hash
    report=json.loads((run/'run.json').read_text()); report['files']['result.json']=_hash(path)
    (run/'run.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match='independently replay'): read_shell_run(run)


def test_qt_shell_draft_and_lifecycle(tmp_path):
    import subprocess,sys
    pytest.importorskip('PySide6'); pytest.importorskip('pyvistaqt')
    run=subprocess.run([sys.executable,str(Path(__file__).with_name('qt_shell_acceptance.py')),str(tmp_path)],
        capture_output=True,text=True,timeout=90,
        env=dict(os.environ,QT_QPA_PLATFORM='windows' if sys.platform=='win32' else 'offscreen'))
    assert run.returncode==0,run.stdout+run.stderr
    assert (tmp_path/'shell-ui-passed.txt').read_text()=='passed'
