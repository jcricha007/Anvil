"""Curved/joined authoring, pressure conservation and native evidence rejection."""
from copy import deepcopy
import json
import os
from pathlib import Path
import threading
import numpy as np
import pytest
from anvil.airframe_shell_models import (AirframeShellCase, airframe_shell_case, airframe_shell_loads,
    expanded_geometry, element_patches, AIRFRAME_SHELL_DRAFT_DEFAULTS,
    validate_airframe_shell_document, case_from_airframe_shell_document)
from anvil.airframe_shell_native import (render_airframe_shell_deck, airframe_shell_result,
    solve_airframe_shell, read_airframe_shell_run)


@pytest.mark.parametrize('configuration',['curved_skin','skin_spar','skin_rib','skin_rib_spar'])
def test_real_curved_geometry_and_shared_node_joints(configuration):
    case=airframe_shell_case(configuration=configuration)
    xyz=np.asarray(case.nodes)
    assert np.linalg.matrix_rank(xyz-xyz.mean(axis=0))==3
    assert np.ptp(np.asarray(case.directors)[0],axis=0).max()>.01
    assert sorted(e for p in case.patches for e in p.elements)==list(range(len(case.quads)))
    for joint in case.joints:
        patches=[p for p in case.patches if p.name in joint.patches]
        nodes=[{n for e in p.elements for n in case.quads[e]} for p in patches]
        assert set(joint.nodes)==nodes[0]&nodes[1]
    expected=expanded_geometry(case)
    for e,p in enumerate(element_patches(case)):
        np.testing.assert_allclose(np.linalg.norm(expected[e,:4]-expected[e,4:8],axis=1),p.thickness_m,atol=1e-16)
    deck=render_airframe_shell_deck(case)
    assert '*STATIC,SOLVER=SPOOLES' in deck and '*NORMAL\n' in deck
    assert deck.count('*SHELL SECTION')==len(case.patches)


def test_curved_pressure_resultant_and_moment_rotate_covariantly():
    x=np.array([2.,3.,6.])/7; y=np.array([3.,-2.,0.])/np.sqrt(13)
    rotation=np.column_stack((x,y,np.cross(x,y))); origin=np.array([.12,-.07,.2])
    case=airframe_shell_case(configuration='skin_rib_spar',pressure_pa=7.,tip_force_n=(0,0,0),axis_x=x,axis_y=y,origin=origin)
    loads=airframe_shell_loads(case)
    expected=rotation@np.array([0.,0.,-2*7*.5*.5*np.sin(.2)])
    np.testing.assert_allclose(loads.sum(axis=0),expected,atol=1e-14)
    np.testing.assert_allclose(np.cross(np.asarray(case.nodes)-origin,loads).sum(axis=0),np.cross(rotation@np.array([.25,0,0]),expected),atol=1e-14)


@pytest.mark.parametrize('change',['unused','duplicate','missing_patch','multiple_patch','missing_joint','extra_joint_node',
    'director_norm','director_flip','smooth_director','midside','unknown_load','unknown_clamp','thickness','overflow'])
def test_invalid_assemblies_are_refused(change):
    d=airframe_shell_case().model_dump(mode='json')
    if change=='unused': d['nodes'].append([2,2,2])
    if change=='duplicate': d['nodes'][1]=d['nodes'][0]
    if change=='missing_patch': d['patches'][0]['elements'].pop()
    if change=='multiple_patch': d['patches'][1]['elements'].append(0)
    if change=='missing_joint': d['joints']=[]
    if change=='extra_joint_node': d['joints'][0]['nodes'].append(0)
    if change=='director_norm': d['directors'][0][0]=[0,0,2]
    if change=='director_flip': d['directors'][0][0]=[-v for v in d['directors'][0][0]]
    if change=='smooth_director': d['directors'][0][1]=[0,0,1]
    if change=='midside': d['quads'][1][7]=d['quads'][0][7]
    if change=='unknown_load': d['forces'][0]['node']=len(d['nodes'])
    if change=='unknown_clamp': d['clamped_nodes'][0]=-1
    if change=='thickness': d['patches'][0]['thickness_m']=1
    if change=='overflow':
        d['nodes']=(np.asarray(d['nodes'])*1e200).tolist()
        for patch in d['patches']: patch['thickness_m']*=1e200
    with pytest.raises(ValueError): AirframeShellCase.model_validate(d)


def test_raw_draft_preserves_incomplete_text_and_strict_shape():
    doc=dict(format='anvil-airframe-shell-draft',version=1,fields=AIRFRAME_SHELL_DRAFT_DEFAULTS.copy())
    assert case_from_airframe_shell_document(doc).joints
    doc['fields']['radius']='.'
    assert validate_airframe_shell_document(doc)==doc
    with pytest.raises(ValueError): case_from_airframe_shell_document(doc)
    doc['fields']['unexpected']='bad'
    with pytest.raises(ValueError): validate_airframe_shell_document(doc)


def exact_membrane():
    from test_shell_panels import tension_patch
    flat,native=tension_patch(); data=flat.model_dump(mode='json')
    patch=dict(name='skin',role='skin',elements=[0],material=data.pop('material'),thickness_m=data.pop('thickness_m'),pressure_pa=data.pop('pressure_pa'))
    data.pop('role'); data['kind']='airframe_shell'; data['patches']=[patch]; data['directors']=[[(0,0,1)]*8]
    return AirframeShellCase.model_validate(data),native


def test_exact_reference_and_independent_result_scope():
    case,native=exact_membrane(); result=airframe_shell_result(case,native)
    assert result['passed'],result['checks']
    assert result['strain_energy_j']==pytest.approx(.5*100*100*.5/(7e10*.1*.002))
    assert result['element_patch']==['skin']
    assert np.shape(result['ip_stress_pa'])==(1,27,6)


@pytest.mark.parametrize('field',['stress','strain','energy','u','f','DISP','FORC'])
def test_native_field_tampering_is_detected(field):
    case,native=exact_membrane(); native=deepcopy(native)
    native[field].flat[0]+=max(float(np.max(np.abs(native[field])))*.1,.001)
    assert not airframe_shell_result(case,native)['passed']


def test_geometry_material_and_thickness_remain_bound_to_native_evidence():
    case,native=exact_membrane()
    native['coordinates'][0,2]+=.0001
    with pytest.raises(RuntimeError,match='expansion'): airframe_shell_result(case,native)
    case,native=exact_membrane(); case.patches[0].material.young_modulus_pa*=2
    assert not airframe_shell_result(case,native)['passed']


def test_smooth_shell_rotation_has_a_separate_local_scope_gate():
    case,native=exact_membrane()
    omega=np.array([.02,0.,0.])
    native['DISP']+=np.cross(omega,native['coordinates'])
    native['u']+=np.cross(omega,np.asarray(case.nodes))
    result=airframe_shell_result(case,native)
    assert result['checks']['maximum_local_rotation_rad']==pytest.approx(.02,rel=1e-4)
    assert result['checks']['maximum_local_rotation_rad']>result['limits']['maximum_local_rotation_rad']
    assert result['checks']['small_displacement_ratio']<.01
    assert not result['passed']


@pytest.mark.parametrize('depth',[0,1,2])
def test_raw_archive_ancestry_rejects_windows_reparse_points(tmp_path,monkeypatch,depth):
    from types import SimpleNamespace
    archive=tmp_path/'parent'/'archive'; archive.mkdir(parents=True)
    target=(archive,*archive.parents)[depth]
    original=Path.lstat
    def lstat(path,*args,**kwargs):
        value=original(path,*args,**kwargs)
        if path==target:
            return SimpleNamespace(st_mode=value.st_mode,st_file_attributes=0x400)
        return value
    monkeypatch.setattr(Path,'lstat',lstat)
    # Rejection must precede opening run.json (which deliberately does not exist).
    with pytest.raises(ValueError,match='reparse'): read_airframe_shell_run(archive)


def native_enabled():
    if os.environ.get('ANVIL_AIRFRAME_NATIVE_TEST')!='1': pytest.skip('Set ANVIL_AIRFRAME_NATIVE_TEST=1 for CalculiX 2.23 acceptance.')


@pytest.mark.parametrize('configuration',['curved_skin','skin_spar','skin_rib','skin_rib_spar'])
def test_native_joint_curvature_and_archive_replay(tmp_path,configuration):
    native_enabled()
    case=airframe_shell_case(configuration=configuration)
    run=solve_airframe_shell(case,tmp_path,executable=os.environ.get('ANVIL_CALCULIX_EXECUTABLE'))
    loaded=read_airframe_shell_run(run)
    assert loaded['result']['passed']
    # A solver's successful completion and rehashed inventory cannot waive physics.
    assert 'Job finished' in (run/'native/solve.stdout.log').read_text()
    lines=(run/'native/model.dat').read_text().splitlines(); active=False
    for i,line in enumerate(lines):
        if line.strip().startswith('forces ('): active=True; continue
        if active and line.strip() and line.strip()[0].isdigit():
            row=line.split(); row[1]=str(float(row[1])+1.); lines[i]=' '.join(row); break
    (run/'native/model.dat').write_text('\n'.join(lines)+'\n')
    from anvil.mystran_native import _hash
    report=json.loads((run/'run.json').read_text()); report['files']['native/model.dat']=_hash(run/'native/model.dat')
    (run/'run.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match='independently replay'): read_airframe_shell_run(run)


def test_native_precancel_retains_failed_evidence(tmp_path):
    native_enabled(); cancel=threading.Event(); cancel.set()
    from anvil.mystran_native import NativeCheckError
    with pytest.raises(NativeCheckError) as error:
        solve_airframe_shell(airframe_shell_case(),tmp_path,executable=os.environ.get('ANVIL_CALCULIX_EXECUTABLE'),cancel_event=cancel)
    report=json.loads((error.value.directory/'run.json').read_text())
    assert report['status']=='canceled' and not report['passed'] and not report['native_solver_executed']


def test_qt_airframe_draft_and_lifecycle(tmp_path):
    import subprocess,sys
    pytest.importorskip('PySide6'); pytest.importorskip('pyvistaqt')
    done=subprocess.run([sys.executable,str(Path(__file__).with_name('qt_airframe_shell_acceptance.py')),str(tmp_path)],
        capture_output=True,text=True,timeout=90,env=dict(os.environ,QT_QPA_PLATFORM='windows' if sys.platform=='win32' else 'offscreen'))
    assert done.returncode==0,done.stdout+done.stderr
