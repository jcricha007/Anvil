"""Protocol/math contracts, never substitutes for a native preCICE pair test."""
import numpy as np
import pytest
import json
from anvil.fsi_coupling import FSISettings,configuration,equilibrium_check
from anvil.fsi_participant import participant_loop,moving_pressure_forces
from anvil.fsi_native import tetra_mesh,verify_deformation

MESH=b'''NDIME= 3
NELEM= 4
10 0 1 4 5 0
10 1 2 4 5 1
10 2 3 4 5 2
10 3 0 4 5 3
NPOIN= 6
0 0 0.1 0
1 0 0.1 1
1 1 0.1 2
0 1 0.1 3
0.5 0.5 0.1 4
0.5 0.5 1.1 5
NMARK= 2
MARKER_TAG= interface
MARKER_ELEMS= 4
5 0 1 4
5 1 2 4
5 2 3 4
5 3 0 4
MARKER_TAG= farfield
MARKER_ELEMS= 4
5 0 5 1
5 1 5 2
5 2 5 3
5 3 5 0
'''


class Participant:
    def __init__(self,rollbacks=2,never=False,checkpoint=True):
        self.n=0;self.rollbacks=rollbacks;self.never=never;self.checkpoint=checkpoint;self.finalized=False
    def set_mesh_vertices(self,mesh,vertices):return list(range(len(vertices)))
    def requires_initial_data(self):return True
    def write_data(self,*args):pass
    def initialize(self):pass
    def is_coupling_ongoing(self):return self.never or self.n<=self.rollbacks
    def requires_writing_checkpoint(self):return self.n==0 and self.checkpoint
    def get_max_time_step_size(self):return 1.
    def read_data(self,*args):return np.full((3,3),self.n+1,dtype=float)
    def advance(self,dt):self.n+=1
    def requires_reading_checkpoint(self):return self.never or self.n<=self.rollbacks
    def is_time_window_complete(self):return not self.requires_reading_checkpoint()
    def finalize(self):self.finalized=True


def test_checkpoint_rollback_and_only_accepted_results():
    p=Participant();calls=[];journal=[]
    def evaluate(field,i):calls.append((i,field.copy()));return field*.5
    result=participant_loop(p,name='Solid',vertices=np.zeros((3,3)),initial=np.zeros((3,3)),
        evaluate=evaluate,max_iterations=5,record=journal.append)
    assert result['iterations']==3 and result['rollbacks']==2 and result['checkpoints']==1
    assert len(result['accepted'])==1 and result['accepted'][0]['iteration']==3
    assert [r['accepted'] for r in journal]==[False,False,True]
    assert [i for i,x in calls]==[1,2,3]
    assert p.finalized


@pytest.mark.parametrize('mode',['limit','checkpoint','nan','shape','solver_failure'])
def test_protocol_failures_never_become_success(mode):
    p=Participant(never=mode=='limit',checkpoint=mode!='checkpoint')
    def evaluate(field,i):
        if mode=='nan':return field*float('nan')
        if mode=='shape':return field[:1]
        if mode=='solver_failure':raise RuntimeError('native solver failed')
        return field
    with pytest.raises((ValueError,RuntimeError)):
        participant_loop(p,name='Fluid',vertices=np.zeros((3,3)),initial=np.zeros((3,3)),evaluate=evaluate,max_iterations=3)
    assert not p.finalized


def test_independent_equilibrium_blocks_false_convergence():
    s=FSISettings(region='top');zero=np.zeros((3,3)).tolist();one=np.ones((3,3)).tolist()
    assert equilibrium_check(dict(incoming=zero,outgoing=one),dict(incoming=one,outgoing=zero),s)['passed']
    assert not equilibrium_check(dict(incoming=zero,outgoing=one),dict(incoming=one,outgoing=one),s)['passed']
    assert not equilibrium_check(dict(incoming=zero,outgoing=one),dict(incoming=zero,outgoing=zero),s)['passed']


def test_configuration_is_one_implicit_equilibrium_window():
    text=configuration(FSISettings(region='top',max_iterations=7,relaxation=.4))
    assert '<max-iterations value="7"/>' in text
    assert 'serial-implicit' in text and 'constraint="conservative"' in text and 'constraint="consistent"' in text
    assert '<max-time value="1"/>' in text and 'acceleration:constant' in text
    with pytest.raises(ValueError):FSISettings(region='top',max_displacement_fraction=.1)


def test_deformation_validates_absolute_position_volume_and_fixed_boundaries():
    from whisper.pressure_exchange import read_surface
    ids,x,t=read_surface(MESH,'interface');target=x.copy();target[4,2]-=.001
    changed=MESH.replace(b'0.5 0.5 0.1 4',b'0.5 0.5 0.099 4')
    report=verify_deformation(MESH,changed,'interface',target)
    assert report['minimum_volume_ratio']>1
    with pytest.raises(ValueError,match='positions'):verify_deformation(MESH,changed,'interface',x)
    with pytest.raises(ValueError,match='inverted|collapsed'):
        verify_deformation(MESH,MESH.replace(b'0.5 0.5 0.1 4',b'0.5 0.5 2.1 4'),'interface',target)
    with pytest.raises(ValueError,match='fixed CFD boundary'):
        verify_deformation(MESH,MESH.replace(b'0.5 0.5 1.1 5',b'0.5 0.5 1.2 5'),'interface',x)


def test_moving_pressure_force_and_virtual_work():
    from whisper.pressure_exchange import read_surface
    ids,x,t=read_surface(MESH,'interface')
    packet=dict(global_point_ids=ids,points_m=x.tolist(),triangles=t,absolute_pressure_pa=[101000.]*len(x),reference_pressure_pa=100000.)
    moved=dict(packet,points_m=(x+np.column_stack((np.zeros((len(x),2)),[0,0,0,0,-.001]))).tolist())
    force=moving_pressure_forces(moved,packet)
    np.testing.assert_allclose(force.sum(axis=0),[0,0,-1000],atol=1e-12)
    assert np.any(force[:,:2])  # normals, not just coordinates, respond to motion
    bad=dict(moved,triangles=[row[::-1] for row in t])
    with pytest.raises(ValueError,match='topology'):moving_pressure_forces(bad,packet)


def test_deformation_rejects_changed_fixed_boundary_identity():
    from whisper.pressure_exchange import read_surface
    _,x,_=read_surface(MESH,'interface')
    with pytest.raises(ValueError,match='boundary markers'):
        verify_deformation(MESH,MESH.replace(b'MARKER_TAG= farfield',b'MARKER_TAG= renamed'),'interface',x)
    changed=MESH.replace(b'5 0 5 1',b'5 1 5 2')
    with pytest.raises(ValueError):verify_deformation(MESH,changed,'interface',x)


def test_equilibrium_cannot_accept_overflow_or_empty_fields():
    s=FSISettings(region='top')
    for field in (np.empty((0,3)).tolist(),np.full((3,3),1e300).tolist()):
        with np.errstate(over='ignore',invalid='ignore'),pytest.raises(ValueError):
            equilibrium_check(dict(incoming=field,outgoing=field),dict(incoming=field,outgoing=field),s)


def test_precanceled_pair_never_starts_or_writes(tmp_path,monkeypatch):
    import threading
    import anvil.fsi_coupling as fsi
    monkeypatch.setattr(fsi.sys,'platform','linux')
    def forbidden(*args,**kwargs):raise AssertionError('pre-canceled run launched a child')
    monkeypatch.setattr(fsi.subprocess,'Popen',forbidden)
    cancel=threading.Event();cancel.set()
    with pytest.raises(InterruptedError,match='before launch'):fsi.run_fsi(tmp_path,cancel_event=cancel)
    assert not list(tmp_path.iterdir())


def test_canonical_recipe_can_tighten_solver_stopping_without_changing_release_gates(tmp_path):
    from test_pressure_exchange import source
    from whisper.models import RunManifest,ConvergenceCriteria
    from whisper.preparation import ExternalFlowRecipe,configuration as flow_configuration
    run=source(tmp_path)
    manifest=RunManifest.model_validate_json((run/'manifest.json').read_text())
    recipe=ExternalFlowRecipe.model_validate_json((tmp_path/'project/prepared/recipe.json').read_text())
    original,_=flow_configuration(manifest.case,run/'inputs/mesh.su2',recipe)
    assert original==(run/'inputs/case.cfg').read_text()
    recipe.convergence_residual_log10=-12
    strict,audit=flow_configuration(manifest.case,run/'inputs/mesh.su2',recipe)
    assert 'CONV_RESIDUAL_MINVAL= -12' in strict
    assert float(audit['settings']['CONV_RESIDUAL_MINVAL'])==-12
    assert ConvergenceCriteria().max_final_density_residual==-6
    for bad in (0,1,float('nan'),float('inf')):
        with pytest.raises(ValueError):
            ExternalFlowRecipe(walls=['interface'],farfield=['farfield'],convergence_residual_log10=bad)


def test_claimed_preparation_never_launches_again(tmp_path,monkeypatch):
    import sys
    import anvil.fsi_coupling as fsi
    monkeypatch.setattr(fsi.sys,'platform','linux')
    monkeypatch.setattr(fsi,'verify_preparation',lambda root:FSISettings(region='wall'))
    (tmp_path/'executables.json').write_text(json.dumps(dict.fromkeys(('su2_cfd','su2_def','calculix'),sys.executable)))
    (tmp_path/'run.lock').write_text('existing owner\n')
    def forbidden(*args,**kwargs):raise AssertionError('claimed preparation launched a child')
    monkeypatch.setattr(fsi.subprocess,'Popen',forbidden)
    with pytest.raises(FileExistsError):fsi.run_fsi(tmp_path)
    assert (tmp_path/'run.lock').read_text()=='existing owner\n'
    assert not (tmp_path/'runtime-pins.json').exists()


@pytest.mark.skipif(__import__('sys').platform!='linux',reason='POSIX process ownership is exercised by Linux CI')
@pytest.mark.parametrize('mode',['failure','cancel','timeout'])
def test_supervisor_stops_peer_and_descendants(tmp_path,monkeypatch,mode):
    """Real OS processes test ownership; these are not simulated physics results."""
    import os
    import sys
    import threading
    import time
    import anvil.fsi_coupling as fsi
    settings=FSISettings(region='wall',total_timeout_s=.8 if mode=='timeout' else 10)
    monkeypatch.setattr(fsi,'verify_preparation',lambda root:settings)
    (tmp_path/'executables.json').write_text(json.dumps(dict.fromkeys(('su2_cfd','su2_def','calculix'),sys.executable)))
    real_popen=fsi.subprocess.Popen;processes=[]
    def launch(command,**kwargs):
        name=command[-1]
        child="import time; time.sleep(60)"
        script=("import subprocess,sys,time; from pathlib import Path; "
                f"p=subprocess.Popen([sys.executable,'-c',{child!r}]); "
                f"Path({(name+'.pid')!r}).write_text(str(p.pid)); "
                + ("time.sleep(.4); sys.exit(7)" if mode=='failure' and name=='Fluid' else "time.sleep(60)"))
        p=real_popen([sys.executable,'-c',script],**kwargs);processes.append(p);return p
    monkeypatch.setattr(fsi.subprocess,'Popen',launch)
    cancel=threading.Event()
    timer=threading.Timer(.6,cancel.set) if mode=='cancel' else None
    if timer:timer.start()
    try:
        with pytest.raises((RuntimeError,InterruptedError,TimeoutError)):fsi.run_fsi(tmp_path,cancel_event=cancel)
    finally:
        if timer:timer.cancel();timer.join()
    assert len(processes)==2 and all(p.poll() is not None for p in processes)
    report=json.loads((tmp_path/'run.json').read_text())
    assert report['passed'] is False and report['status']==('canceled' if mode=='cancel' else 'failed')
    for path in tmp_path.glob('*.pid'):
        pid=int(path.read_text())
        for _ in range(40):
            try:
                state=__import__('pathlib').Path(f'/proc/{pid}/stat').read_text().split(') ')[1][0]
            except FileNotFoundError:break
            if state=='Z':break  # Killed descendant awaiting its system reaper.
            time.sleep(.05)
        else:pytest.fail(f'Owned descendant {pid} is still running')


def test_windows_cannot_launch_native_pair(tmp_path):
    import sys
    from anvil.fsi_coupling import run_fsi
    if sys.platform.startswith('linux'):pytest.skip('Windows admission test')
    with pytest.raises(RuntimeError,match='Linux/WSL'):run_fsi(tmp_path)


def test_portable_preparation_replays_and_blocks_unclamped_perimeter(tmp_path):
    from test_pressure_exchange import source
    from whisper.pressure_exchange import export_pressure
    from anvil.solids import SolidMesh,SolidCase,SolidSupport,EDGES
    from anvil.fsi_coupling import prepare_fsi,verify_preparation
    run=source(tmp_path);bundle=tmp_path/'pressure'
    export_pressure(run,bundle,marker='interface',reference_pressure_pa=100325)
    corners=np.array([[0.,0,0],[0.,1,0],[1.,0,0],[0.,0,-1]])
    nodes=np.vstack((corners,[(corners[a]+corners[b])/2 for a,b in EDGES]))
    mesh=SolidMesh(nodes=nodes.tolist(),tetrahedra=[tuple(range(10))],face_regions={'wall':[(0,1)]})
    case=SolidCase(mesh=mesh,supports=[SolidSupport(node=i) for i in mesh.region_nodes('wall')])
    recipe=json.loads((tmp_path/'project/prepared/recipe.json').read_text())
    binaries=dict(su2_cfd='/opt/su2/SU2_CFD',su2_def='/opt/su2/SU2_DEF',calculix='/opt/calculix/ccx')
    prepared=prepare_fsi(bundle,case,recipe,FSISettings(region='wall'),tmp_path/'pair',**binaries)
    assert verify_preparation(prepared).region=='wall'
    (prepared/'settings.json').write_text('{}')
    with pytest.raises(ValueError,match='preparation changed'):verify_preparation(prepared)
    loose_midpoint=case.model_copy(deep=True)
    loose_midpoint.supports=[support for support in case.supports if support.node!=4]
    with pytest.raises(ValueError,match='midnodes'):
        prepare_fsi(bundle,loose_midpoint,recipe,FSISettings(region='wall'),tmp_path/'loose-edge',**binaries)
    assert not (tmp_path/'loose-edge').exists()
    case=SolidCase(mesh=mesh,supports=[SolidSupport(node=i) for i in (3,7,8,9)])
    with pytest.raises(ValueError,match='perimeter'):
        prepare_fsi(bundle,case,recipe,FSISettings(region='wall'),tmp_path/'bad-pair',**binaries)
    assert not (tmp_path/'bad-pair').exists()


@pytest.mark.skipif(__import__('sys').platform!='linux',reason='POSIX runner is exercised by Linux CI')
def test_serial_runner_timeout_and_completed_exit(tmp_path):
    import sys
    from anvil.fsi_native import serial_process
    done=tmp_path/'done';done.mkdir()
    outcome=serial_process(command=[sys.executable,'-c','print("complete")'],working_directory=done,
        stdout_path=done/'stdout.log',stderr_path=done/'stderr.log',timeout_seconds=5)
    assert outcome.status=='completed' and outcome.return_code==0
    timeout=tmp_path/'timeout';timeout.mkdir()
    outcome=serial_process(command=[sys.executable,'-c','import time; time.sleep(60)'],working_directory=timeout,
        stdout_path=timeout/'stdout.log',stderr_path=timeout/'stderr.log',timeout_seconds=.2)
    assert outcome.status=='timed_out' and outcome.timed_out and outcome.return_code is not None
