"""Protocol tests are not a replacement for native curved-patch qualification."""
import importlib.util
from pathlib import Path
import numpy as np
import pytest
from anvil.general_fsi import GeneralFSISettings, Budget, iterate, residuals


def settings(**kwargs):return GeneralFSISettings(region='interface',**kwargs)


def test_iterative_equilibrium_and_rollback_are_distinct_from_process_success():
    rows=[]; restores=[]; calls=[]
    def fluid(u,i):calls.append((i,u.copy()));return np.full_like(u,1.)+.1*u
    def solid(f,i):return .0001*f
    result=iterate(settings(),initial=np.zeros((3,3)),length_m=1,fluid=fluid,solid=solid,
                   restore=lambda:restores.append(True),record=rows.append)
    assert result['accepted'] and result['iteration']>2
    assert len(restores)==len(rows)==len(calls)
    assert [x['accepted'] for x in rows]==[False]*(len(rows)-1)+[True]
    assert result['checks']['displacement_error_m']<=result['checks']['displacement_limit_m']
    for before,after in zip(rows,rows[1:]):
        np.testing.assert_array_equal(after['displacement_in_m'],
            np.asarray(before['displacement_in_m'])+.5*(np.asarray(before['displacement_out_m'])-before['displacement_in_m']))


@pytest.mark.parametrize('bad',['shape','nan','solver','limit','displacement'])
def test_failed_participant_or_nonconvergence_never_commits(bad):
    rows=[]
    def fluid(u,i):
        if bad=='solver':raise RuntimeError('owned native failure')
        if bad=='shape':return np.zeros((2,3))
        if bad=='nan':return u+np.nan
        return u+1
    with pytest.raises((ValueError,RuntimeError)):
        iterate(settings(max_iterations=2),initial=np.zeros((3,3)),length_m=1,
            fluid=fluid,solid=lambda f,i:np.full_like(f,.1 if bad=='displacement' else .0001),
            restore=lambda:None,record=rows.append)
    assert not any(row['accepted'] for row in rows)


def test_force_convergence_is_required_even_when_displacements_match():
    u=np.zeros((3,3));f=np.ones_like(u)
    assert not residuals(u,u,f,-f,settings())['passed']
    assert not residuals(u,u,f,None,settings())['passed']
    assert residuals(u,u,f,f,settings())['passed']
    with pytest.raises(ValueError):residuals(u,u,f*1e308,-f*1e308,settings())


def test_cancel_deadline_and_evidence_budget(tmp_path,monkeypatch):
    class Cancel:
        def is_set(self):return True
    with pytest.raises(InterruptedError):Budget(settings(),tmp_path,Cancel()).check()
    budget=Budget(settings(),tmp_path);budget.start-=99999
    with pytest.raises(TimeoutError):budget.check()
    monkeypatch.setattr('anvil.fsi_native.scan_budget',lambda *a:(_ for _ in ()).throw(ValueError('full')))
    with pytest.raises(ValueError,match='budget'):Budget(settings(),tmp_path).check()


def test_budget_throttles_tree_scans_but_not_cancel_or_deadline(tmp_path,monkeypatch):
    clock=[100.];scans=[];canceled=[False]
    monkeypatch.setattr('anvil.general_fsi.time.monotonic',lambda:clock[0])
    monkeypatch.setattr('anvil.fsi_native.scan_budget',lambda *args:scans.append(clock[0]))
    class Cancel:
        def is_set(self):return canceled[0]
    budget=Budget(settings(),tmp_path,Cancel())
    for _ in range(100):budget.check()
    assert scans==[100.]
    clock[0]=101.1;budget.check()
    assert scans==[100.,101.1]
    canceled[0]=True
    with pytest.raises(InterruptedError):budget.check()
    assert len(scans)==2
    canceled[0]=False
    deadline=Budget(settings(total_timeout_s=.5),tmp_path)
    deadline.check();clock[0]+=.6
    with pytest.raises(TimeoutError):deadline.check()


def test_forced_publication_budget_scan_detects_growth_inside_throttle_window(tmp_path,monkeypatch):
    calls=[]
    def scan(*args):
        calls.append(True)
        if len(calls)>1:raise ValueError('Evidence grew beyond its limit')
    monkeypatch.setattr('anvil.fsi_native.scan_budget',scan)
    monkeypatch.setattr('anvil.general_fsi.time.monotonic',lambda:100.)
    budget=Budget(settings(),tmp_path);budget.check();budget.check()
    assert len(calls)==1
    with pytest.raises(ValueError,match='budget'):budget.check(force_evidence=True)
    assert len(calls)==2


def test_curved_benchmark_is_valid_connected_three_dimensional_surface():
    path=Path(__file__).parents[1]/'scripts/validate_general_fsi.py'
    spec=importlib.util.spec_from_file_location('native_case_fixture',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    raw,case=module.reference_cases()
    from whisper.pressure_exchange import read_surface
    from anvil.fsi_native import tetra_mesh
    from anvil.general_fsi_native import interfaces,loaded_case
    ids,x,tri=read_surface(raw,'interface');tetra_mesh(raw)
    packet=dict(units='SI',frame='+x aft, +y right, +z up',normal_convention='solid_outward',
        global_point_ids=ids,points_m=x.tolist(),triangles=tri)
    nodes,transfer=interfaces(case,packet,settings())
    assert np.linalg.matrix_rank(x-x.mean(axis=0))==3
    assert len(case.mesh.tetrahedra)==24
    u=np.random.default_rng(7).normal(size=(len(nodes),3))*1e-5
    f=np.random.default_rng(8).normal(size=x.shape)
    assert transfer.audit(u,f)['passed']
    assert len(loaded_case(case,nodes,transfer.forces(f)).forces)>0


def test_preserved_capsule_trial_keeps_exact_settings_and_roles(tmp_path):
    import hashlib,json
    from anvil.general_fsi_native import _saved_capsule_trial
    from whisper.legacy_capsule import admit_capsule
    # Exercise the installed producer API without importing another checkout's test suite.
    from test_pressure_exchange import MESH
    from whisper.workbench.cfd_run3d import build_run3d_case
    expected_roles = {"interface": "wall", "outer": "farfield"}
    mesh = tmp_path / "mesh.su2"
    mesh.write_bytes(MESH)
    cfg, _ = build_run3d_case(
        mesh, {"SOLVER": "EULER", "REF_AREA": "1", "REF_LENGTH": "1", "REYNOLDS_LENGTH": "1"},
        walls=["interface"], farfield=["outer"], symmetry=[],
    )
    admission = admit_capsule(cfg.encode("ascii"), MESH, roles=expected_roles,
                              confirmed_mesh_frame=True, mesh_reference=mesh.name)
    source=tmp_path/'cfd/source';(source/'inputs').mkdir(parents=True)
    (source/'inputs/case.cfg').write_bytes(admission.config)
    (source/'admission.json').write_bytes(admission.admission_json)
    changed=MESH.replace(b'1 0 0 1',b'1.001 0 0 1')
    path=_saved_capsule_trial(tmp_path,tmp_path/'trial',changed)
    assert path.read_bytes()==admission.config
    assert (path.parent/'mesh.su2').read_bytes()==changed
    from whisper.legacy_owned_run import read_saved_case
    config,mesh,roles,pins=read_saved_case(path,'case.json')
    assert roles==expected_roles and mesh==changed and config==admission.config
    (source/'inputs/case.cfg').write_bytes(admission.config+b'UNSUPPORTED_PHYSICS= YES\n')
    with pytest.raises(ValueError,match='Unsupported'):_saved_capsule_trial(tmp_path,tmp_path/'bad',changed)


def test_unsupported_transient_regime_and_unbounded_iterations_are_rejected():
    with pytest.raises(ValueError):GeneralFSISettings(region='wall',regime='transient')
    with pytest.raises(ValueError):settings(max_iterations=500)


def test_forged_completed_report_is_not_a_native_result(tmp_path):
    import json
    from anvil.general_fsi_native import read_general_fsi_run,BACKEND,SCOPE
    (tmp_path/'run.json').write_text(json.dumps(dict(format='anvil-general-fsi-run',schema_version=1,
        status='equilibrium_checks_passed',passed=True,iterations=2,files={},backend=BACKEND,scope=SCOPE)))
    with pytest.raises(ValueError,match='inventory'):read_general_fsi_run(tmp_path)


def test_general_fsi_draft_is_bounded_and_incomplete_drafts_are_allowed():
    from anvil.general_fsi import GENERAL_FSI_DEFAULTS,validate_general_fsi_document
    draft=dict(format='anvil-general-fsi-draft',version=1,fields=GENERAL_FSI_DEFAULTS.copy())
    assert validate_general_fsi_document(draft)==draft
    draft['fields']['output']='x'*2049
    with pytest.raises(ValueError):validate_general_fsi_document(draft)


@pytest.mark.parametrize('target',['motion','config','force','commit','runtime','pressure'])
def test_native_replay_rejects_resealed_semantic_tampering(tmp_path,target):
    import os,shutil,json
    source=os.environ.get('ANVIL_GENERAL_FSI_REPLAY_DIR')
    if not source:pytest.skip('Requires real native general FSI evidence')
    from anvil.general_fsi_native import read_general_fsi_run,_inventory
    root=tmp_path/'native';shutil.copytree(source,root)
    report=json.loads((root/'run.json').read_text());last=root/'iteration-0001'
    if target=='motion':
        p=last/'mesh-motion/surface_positions.dat';p.write_text(p.read_text().replace('0.1','0.2',1))
    elif target=='config':
        p=last/'mesh-motion/case.cfg';p.write_text(p.read_text().replace('DEFORM_NONLINEAR_ITER= 1','DEFORM_NONLINEAR_ITER= 2'))
    else:
        p={'force':last/'exchange.json','commit':root/'committed.json','runtime':last/'mesh-motion/runtime-pin.json',
           'pressure':last/'pressure.json'}[target]
        value=json.loads(p.read_text())
        if target=='force':value['force_n'][0][0]+=.1
        if target=='commit':value['solid_displacement_m'][0][0]+=.1
        if target=='runtime':value['executable_sha256']='a'*64
        if target=='pressure':value['absolute_pressure_pa'][0]+=1
        p.write_text(json.dumps(value))
    report['files']=_inventory(root,('run.json',));(root/'run.json').write_text(json.dumps(report))
    with pytest.raises(ValueError):read_general_fsi_run(root)


def test_native_replay_can_be_canceled(tmp_path):
    import os
    source=os.environ.get('ANVIL_GENERAL_FSI_REPLAY_DIR')
    if not source:pytest.skip('Requires real native general FSI evidence')
    from anvil.general_fsi_native import read_general_fsi_run
    calls=[]
    def stop():
        calls.append(True)
        if len(calls)>20:raise InterruptedError('review canceled')
    with pytest.raises(InterruptedError):read_general_fsi_run(source,checkpoint=stop)
