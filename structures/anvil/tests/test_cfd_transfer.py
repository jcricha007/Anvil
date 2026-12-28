"""Numerical transfer and hostile-input tests; native acceptance is separate."""
import copy
import numpy as np
import pytest
from anvil.solids import SolidMesh,SolidCase,SolidSupport,SolidForce,EDGES
from anvil.cfd_transfer import build_operator,map_pressure,pressure_forces


def interface():
    corners=np.array([[0.,0,0],[1.,0,0],[0.,1,0],[0.,0,1]])
    nodes=np.vstack((corners,[(corners[a]+corners[b])/2 for a,b in EDGES]))
    mesh=SolidMesh(nodes=nodes.tolist(),tetrahedra=[tuple(range(10))],face_regions={'wall':[(0,1)]})
    case=SolidCase(mesh=mesh,supports=[SolidSupport(node=i) for i in (3,7,8,9)])
    ids=[0,2,1,6,5,4]
    packet=dict(format='whisper-pressure-surface',schema_version=1,units='SI',normal_convention='solid_outward',
        points_m=nodes[ids].tolist(),triangles=[[0,3,5],[3,1,4],[5,4,2],[3,4,5]],
        absolute_pressure_pa=[101000.]*6,reference_pressure_pa=100000.)
    return packet,case


def test_force_moment_and_virtual_work():
    packet,case=interface(); original=case.model_dump(mode='json')
    packet['absolute_pressure_pa']=(100000+1000+200*np.asarray(packet['points_m'])[:,0]).tolist()
    mapped,audit=map_pressure(packet,case,'wall')
    assert case.model_dump(mode='json')==original
    np.testing.assert_allclose(audit['source_force_n'],[0,0,500+100/3],atol=1e-10)
    np.testing.assert_allclose(audit['target_force_n'],audit['source_force_n'],atol=1e-10)
    np.testing.assert_allclose(audit['target_moment_nm'],audit['source_moment_nm'],atol=1e-10)
    h=build_operator(packet['points_m'],packet['triangles'],case.mesh,'wall')
    u=np.random.default_rng(3).normal(size=(10,3)); fluid=pressure_forces(packet)
    assert np.sum((h@u)*fluid)==pytest.approx(np.sum(u*(h.T@fluid)),rel=1e-13)
    np.testing.assert_allclose(h@np.asarray(case.mesh.nodes),packet['points_m'],atol=1e-14)
    assert mapped.forces


@pytest.mark.parametrize('kind',['offset','normal','area','duplicate','nonfinite','missing_region','loaded'])
def test_invalid_interfaces_are_blocked(kind):
    packet,case=interface();region='wall'
    if kind=='offset': packet['points_m']=(np.asarray(packet['points_m'])+[0,0,.001]).tolist()
    if kind=='normal': packet['triangles']=[t[::-1] for t in packet['triangles']]
    if kind=='area': packet['points_m']=(np.asarray(packet['points_m'])*.9).tolist()
    if kind=='duplicate': packet['triangles'].append(packet['triangles'][0])
    if kind=='nonfinite': packet['absolute_pressure_pa'][0]=float('nan')
    if kind=='missing_region': region='absent'
    if kind=='loaded': case.forces=[SolidForce(node=0,force_n=(1,0,0))]
    with pytest.raises(ValueError):map_pressure(packet,case,region)


def test_explicit_reference_pressure_and_rigid_motion():
    packet,case=interface();packet['reference_pressure_pa']=101000
    mapped,audit=map_pressure(packet,case,'wall')
    assert mapped.forces==[]
    np.testing.assert_allclose(audit['target_force_n'],0)
    h=build_operator(packet['points_m'],packet['triangles'],case.mesh,'wall')
    y=np.asarray(case.mesh.nodes);x=np.asarray(packet['points_m'])
    rotation=np.array([.03,.07,.01]);translation=np.array([.1,.2,.3])
    np.testing.assert_allclose(h@(np.cross(rotation,y)+translation),np.cross(rotation,x)+translation,atol=1e-14)


def test_nonmatching_quadratic_interpolation():
    packet,case=interface()
    # Refine each CFD triangle without changing the structural interface.
    points=list(packet['points_m']); triangles=[];cache={}
    for a,b,c in packet['triangles']:
        mids=[]
        for i,j in ((a,b),(b,c),(c,a)):
            key=tuple(sorted((i,j)))
            if key not in cache:
                cache[key]=len(points);points.append(((np.asarray(points[i])+points[j])/2).tolist())
            mids.append(cache[key])
        ab,bc,ca=mids;triangles.extend([[a,ab,ca],[ab,b,bc],[ca,bc,c],[ab,bc,ca]])
    packet.update(points_m=points,triangles=triangles,absolute_pressure_pa=[101000.]*len(points))
    h=build_operator(points,triangles,case.mesh,'wall')
    field=lambda x: x[:,0]**2+2*x[:,1]**2+x[:,0]*x[:,1]
    np.testing.assert_allclose(h@field(np.asarray(case.mesh.nodes)),field(np.asarray(points)),atol=1e-14)
    _,audit=map_pressure(packet,case,'wall')
    np.testing.assert_allclose(audit['target_force_n'],[0,0,500],atol=1e-10)


def test_fractional_connectivity_and_duplicate_points_are_rejected():
    packet,case=interface()
    packet['triangles'][0][0]=.1
    with pytest.raises(ValueError,match='Invalid'):map_pressure(packet,case,'wall')
    packet,case=interface();packet['points_m'].append(packet['points_m'][0]);packet['absolute_pressure_pa'].append(101000.)
    with pytest.raises(ValueError,match='unique'):map_pressure(packet,case,'wall')


@pytest.mark.parametrize('cancel',[False,True])
def test_failed_solve_retains_immutable_inputs_and_cannot_reopen(tmp_path,monkeypatch,cancel):
    import json,threading
    from test_pressure_exchange import source
    from whisper.pressure_exchange import export_pressure,inspect_pressure
    from anvil.cfd_transfer import run_one_way,read_one_way_run
    from anvil.mystran_native import NativeCheckError
    import anvil.calculix
    run=source(tmp_path);bundle=tmp_path/'pressure'
    packet=export_pressure(run,bundle,marker='interface',reference_pressure_pa=100325)
    corners=np.array([[0.,0,0],[0.,1,0],[1.,0,0],[0.,0,-1]])
    nodes=np.vstack((corners,[(corners[a]+corners[b])/2 for a,b in EDGES]))
    mesh=SolidMesh(nodes=nodes.tolist(),tetrahedra=[tuple(range(10))],face_regions={'wall':[(0,1)]})
    case=SolidCase(mesh=mesh,supports=[SolidSupport(node=i) for i in (3,7,8,9)])
    before=case.model_dump(mode='json');event=threading.Event()
    def failure(*args,**kwargs):
        case.name='Edited while solver was running'
        if cancel:event.set()
        raise RuntimeError('Solver failed')
    monkeypatch.setattr(anvil.calculix,'solve_solid',failure)
    with pytest.raises(NativeCheckError) as error:
        run_one_way(bundle,case,'wall',tmp_path/'runs',cancel_event=event)
    root=error.value.directory
    assert json.loads((root/'unloaded-case.json').read_text())==before
    assert inspect_pressure(root/'cfd')==packet
    assert json.loads((root/'transfer.json').read_text())['native_result_passed'] is False
    assert json.loads((root/'coupling-run.json').read_text())['status']==('canceled' if cancel else 'failed')
    with pytest.raises(ValueError,match='did not complete'):read_one_way_run(root)


def test_pre_canceled_one_way_never_creates_a_run(tmp_path):
    import threading
    from anvil.cfd_transfer import run_one_way
    event=threading.Event();event.set();_,case=interface()
    with pytest.raises(InterruptedError):run_one_way(tmp_path/'missing',case,'wall',tmp_path/'runs',cancel_event=event)
    assert not (tmp_path/'runs').exists()


def test_cancel_during_internal_replay_retains_but_never_verifies_run(tmp_path, monkeypatch):
    import json, threading
    from test_pressure_exchange import source
    from whisper.pressure_exchange import export_pressure
    import anvil.calculix
    import anvil.cfd_transfer as transfer
    from anvil.mystran_native import NativeCheckError

    run = source(tmp_path); bundle = tmp_path/'pressure'
    export_pressure(run, bundle, marker='interface', reference_pressure_pa=100325)
    corners = np.array([[0.,0,0],[0.,1,0],[1.,0,0],[0.,0,-1]])
    nodes = np.vstack((corners,[(corners[a]+corners[b])/2 for a,b in EDGES]))
    mesh = SolidMesh(nodes=nodes.tolist(), tetrahedra=[tuple(range(10))],
                     face_regions={'wall':[(0,1)]})
    case = SolidCase(mesh=mesh, supports=[SolidSupport(node=i) for i in (3,7,8,9)])
    event = threading.Event(); original_replay = transfer.read_one_way_run

    def solve(*args, **kwargs):
        native = tmp_path/'native-result'; native.mkdir()
        return native

    def cancel_replay(directory, *, _check_state=True, checkpoint):
        assert _check_state is False
        event.set(); checkpoint()
        pytest.fail('Canceled internal replay continued')

    monkeypatch.setattr(anvil.calculix, 'solve_solid', solve)
    monkeypatch.setattr(transfer, 'read_one_way_run', cancel_replay)
    with pytest.raises(NativeCheckError) as error:
        transfer.run_one_way(bundle, case, 'wall', tmp_path/'runs', cancel_event=event)
    root = error.value.directory
    state = json.loads((root/'coupling-run.json').read_text())
    assert state['status'] == 'canceled' and state['passed'] is False
    assert (root/'solid').is_dir()
    with pytest.raises(ValueError, match='did not complete'):
        original_replay(root)


def test_archive_replay_forwards_checkpoint_into_solid_evidence(tmp_path, monkeypatch):
    import json
    import anvil.solid_archives as archives
    from anvil.cfd_transfer import read_one_way_run

    root = tmp_path/'run'; root.mkdir()
    (root/'coupling-run.json').write_text(json.dumps(
        {'format':'anvil-one-way-run', 'status':'verified', 'passed':True}))
    calls = []
    def checkpoint():
        calls.append(1)
        if len(calls) == 2:
            raise InterruptedError('cancel solid replay')
    def solid(directory, *, checkpoint):
        checkpoint()
        pytest.fail('Canceled solid replay continued')
    monkeypatch.setattr(archives, 'read_solid_run', solid)
    with pytest.raises(InterruptedError, match='solid replay'):
        read_one_way_run(root, checkpoint=checkpoint)


def test_native_parse_and_element_checks_cancel_without_loading_optional_mesher():
    from anvil.calculix import read_native_solid
    from anvil.solid_results import solid_result

    with pytest.raises(InterruptedError, match='native parse'):
        read_native_solid(None, None, checkpoint=lambda: (_ for _ in ()).throw(
            InterruptedError('cancel native parse')))

    _, case = interface(); n = len(case.mesh.nodes); ne = len(case.mesh.tetrahedra)
    raw = {
        'displacement_m': np.zeros((n, 3)), 'native_force_n': np.zeros((n, 3)),
        'nodal_stress_pa': np.zeros((n, 6)), 'ip_stress_pa': np.zeros((ne, 4, 6)),
        'ip_strain_tensor': np.zeros((ne, 4, 6)),
        'ip_energy_density_j_m3': np.zeros((ne, 4)),
    }
    completed = []
    baseline = solid_result(case, raw)
    assert solid_result(case, raw, checkpoint=lambda: completed.append(1)) == baseline
    assert len(completed) >= 3
    calls = []
    def checkpoint():
        calls.append(1)
        if len(calls) == 2:
            raise InterruptedError('cancel element checks')
    with pytest.raises(InterruptedError, match='element checks'):
        solid_result(case, raw, checkpoint=checkpoint)


def test_static_archive_hashing_and_native_reader_checkpoint(tmp_path, monkeypatch):
    import hashlib, json
    import anvil.calculix as calculix
    import anvil.solid_archives as archives

    root = tmp_path/'solid'; (root/'native').mkdir(parents=True)
    raw = {'field':[1.]}; computed = {'passed':True, 'checks':{'residual':0.}}
    payloads = {
        'request.json': b'{}', 'result.json': json.dumps(computed).encode(),
        'native-results.json': json.dumps(raw).encode(), 'native/model.inp': b'DECK',
        'native/model.frd': b'FRD', 'native/model.dat': b'DAT',
        'native/version.stdout.log': b'Version 2.23',
        'native/solve.stdout.log': b'Job finished',
    }
    for name, content in payloads.items():
        path = root/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
    report = dict(kind='solid_run', backend='calculix', backend_version=calculix.CCX_VERSION,
                  pyccx_version=calculix.PYCCX_VERSION,
                  tolerance_relative=calculix.CHECK_TOLERANCE,
                  status='physical_checks_passed', passed=True,
                  native_solver_executed=True, native_solver_completed=True,
                  oversize_artifacts=[], executable_sha256='0'*64,
                  files={name:hashlib.sha256(content).hexdigest()
                         for name, content in payloads.items()},
                  request_sha256='request-digest', checks=computed['checks'], schema_version='1.0')
    (root/'run.json').write_text(json.dumps(report))

    class CaseType:
        @classmethod
        def model_validate_json(cls, value):
            return object()

    native = []
    def read_native(case, directory, *, checkpoint):
        native.append(directory)
        checkpoint()
        return raw

    monkeypatch.setattr(calculix, 'read_native_solid', read_native)
    monkeypatch.setattr(archives, 'case_digest', lambda case: 'request-digest')
    arguments = dict(case_type=CaseType, render_deck=lambda case: 'DECK',
                     check_result=lambda case, fields: computed, kind='solid_run')

    hash_calls = []
    def cancel_hashing():
        hash_calls.append(1)
        if len(hash_calls) == 4:
            raise InterruptedError('cancel archive hashing')
    with pytest.raises(InterruptedError, match='archive hashing'):
        archives._read_static_run(root, checkpoint=cancel_hashing, **arguments)
    assert len(hash_calls) == 4 and native == []

    inside_native = False
    def cancel_native():
        if inside_native:
            raise InterruptedError('cancel native reader')
    def read_and_cancel(case, directory, *, checkpoint):
        nonlocal inside_native
        inside_native = True
        checkpoint()
    monkeypatch.setattr(calculix, 'read_native_solid', read_and_cancel)
    with pytest.raises(InterruptedError, match='native reader'):
        archives._read_static_run(root, checkpoint=cancel_native, **arguments)

    monkeypatch.setattr(calculix, 'read_native_solid', read_native)
    loaded = archives._read_static_run(root, checkpoint=lambda: None, **arguments)
    assert loaded['raw'] == raw and native[-1] == root/'native'


@pytest.mark.parametrize('target,read_called', [(4, False), (5, True)])
def test_native_parser_checkpoints_surround_parser_read(tmp_path, monkeypatch, target, read_called):
    import sys, types
    import anvil.calculix as calculix
    _, case = interface(); work = tmp_path/'native'; work.mkdir()
    (work/'model.frd').write_text(
        'header1PSTEP -1 -3\n1PSTEP -1 -3\n1PSTEP -1 -3\n9999')
    (work/'model.dat').write_text('')

    instances = []
    class Processor:
        def __init__(self, path):
            self.read_called = False; instances.append(self)
        def read(self):
            self.read_called = True

    package = types.ModuleType('pyccx'); package.__path__ = []
    results = types.ModuleType('pyccx.results'); results.ResultProcessor = Processor
    package.results = results
    monkeypatch.setitem(sys.modules, 'pyccx', package)
    monkeypatch.setitem(sys.modules, 'pyccx.results', results)
    monkeypatch.setattr(calculix, 'require_pyccx', lambda: None)
    calls = []
    def checkpoint():
        calls.append(1)
        if len(calls) == target:
            raise InterruptedError('cancel parser boundary')
    with pytest.raises(InterruptedError, match='parser boundary'):
        calculix.read_native_solid(case, work, checkpoint=checkpoint)
    assert len(calls) == target and instances[0].read_called is read_called


def test_native_dat_iteration_checkpoint_without_pyccx(tmp_path, monkeypatch):
    import sys, types
    import anvil.calculix as calculix
    _, case = interface(); work = tmp_path/'native'; work.mkdir()
    (work/'model.frd').write_text(
        'header1PSTEP -1 -3\n1PSTEP -1 -3\n1PSTEP -1 -3\n9999')
    (work/'model.dat').write_text('\n'*2050)
    n = len(case.mesh.nodes); nt = len(case.mesh.tetrahedra)
    stress = np.zeros((n, 7)); stress[:, 0] = np.arange(1, n+1)
    ip = np.zeros((nt*4, 8)); ip[:, 0] = 1; ip[:, 1] = np.arange(1, 5)

    instances = []
    class Processor:
        numIncrements = 1
        nodes = (np.arange(1, n+1), np.asarray(case.mesh.nodes))
        def __init__(self, path):
            self.read_called = False; instances.append(self)
        def read(self):
            self.read_called = True
        def lastIncrement(self):
            return {'stress':stress, 'elStress':ip}

    package = types.ModuleType('pyccx'); package.__path__ = []
    results = types.ModuleType('pyccx.results'); results.ResultProcessor = Processor
    package.results = results
    monkeypatch.setitem(sys.modules, 'pyccx', package)
    monkeypatch.setitem(sys.modules, 'pyccx.results', results)
    monkeypatch.setattr(calculix, 'require_pyccx', lambda: None)
    monkeypatch.setattr(calculix, '_frd_topology', lambda text:
                        ([1], [6], (np.asarray(case.mesh.tetrahedra)+1).tolist()))
    calls = []
    def checkpoint():
        calls.append(1)
        if len(calls) == 7:
            raise InterruptedError('cancel DAT scan')
    with pytest.raises(InterruptedError, match='DAT scan'):
        calculix.read_native_solid(case, work, checkpoint=checkpoint)
    assert len(calls) == 7 and instances[0].read_called
