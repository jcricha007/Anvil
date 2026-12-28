"""Synthetic recorded facts test integrity only, never physical validation."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import pytest
from anvil import scoped_structural_inspection as api
from anvil.io import case_digest
from anvil.structural_projects import StructuralProject, compile_case


def encoded(value):return json.dumps(value,allow_nan=False).encode()


@pytest.fixture
def project_bytes():
    return (Path(__file__).parents[1]/'examples/structural-project.json').read_bytes()


def make_snapshot(raw, status='project_checks_passed'):
    p=StructuralProject.model_validate_json(raw)
    members={'request.json':raw}; records=[];rows=[]
    for i,(case,factor) in enumerate((c,f) for c in p.cases for f in c.factors):
        request=compile_case(p,case,factor);directory=f'solves/displacement-test{i}'
        members[directory+'/request.json']=request.model_dump_json().encode()
        members[directory+'/run.json']=encoded(dict(kind='displacement_static_run',
            request_sha256=case_digest(request),executable_sha256='a'*64,
            schema_version='1.0',status='physical_checks_passed',passed=True,
            native_solver_executed=True,native_solver_completed=True))
        records.append(dict(case=case.name,factor=factor,directory=directory))
        rows.append(dict(case=case.name,factor=factor,passed=True,checks={'recorded':0.1},
            max_displacement_m=0.2,max_ip_von_mises_pa=0.3,strain_energy_j=0.4,
            applied_force_work_j=0.5,prescribed_reaction_work_j=-0.1,maximum_principal_strain=0.2))
    members['result.json']=encoded(dict(kind='structural_project_result',passed=True,rows=rows))
    report=dict(schema_version='1.0',kind='structural_project_run',request_sha256=case_digest(p),
        status=status,passed=(status=='project_checks_passed'),records=records,linked_artifacts=[],oversize_artifacts=[])
    reseal(members,report)
    return members


def reseal(members,report=None):
    if report is None:report=json.loads(members['run.json'])
    report['files']={n:sha256(v).hexdigest() for n,v in members.items() if n!='run.json'}
    members['run.json']=encoded(report)


def test_project_and_snapshot_are_pure_and_explicit(project_bytes,monkeypatch):
    snap=make_snapshot(project_bytes);before=dict(snap)
    def forbidden(*a,**kw):raise AssertionError('No file/process/native replay allowed')
    import subprocess
    import anvil.structural_project_runs as replay
    monkeypatch.setattr(replay,'read_structural_project_run',forbidden)
    monkeypatch.setattr(replay,'run_structural_project',forbidden)
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    monkeypatch.setattr(Path,'read_bytes',forbidden)
    monkeypatch.setattr(Path,'write_bytes',forbidden)
    report=api.inspect_structural_run_snapshot(snap)
    assert report['captured_integrity']=='passed'
    assert report['recorded_passed'] is True
    assert report['native_replay']=='not_performed'
    assert report['physical_qualification']=='not_assessed'
    assert report['project']['nodes']==403
    assert len(report['recorded_rows'])==6
    assert snap==before


@pytest.mark.parametrize('mutation',['missing','unlisted','checksum','path','alias','passed_int',
    'factor_bool','order','row_bool','row_case','child_case','mixed_runtime','aggregate','status','nonfinite','linked','no_result'])
def test_snapshot_refusals(project_bytes,mutation):
    members=make_snapshot(project_bytes);report=json.loads(members['run.json'])
    if mutation=='missing':members.pop('request.json')
    elif mutation=='unlisted':members['extra']=b'bad'
    elif mutation=='checksum':members['request.json']+=b' '
    elif mutation=='path':report['files']['../escape']='a'*64
    elif mutation=='alias':report['files']['REQUEST.json']='a'*64
    elif mutation=='passed_int':report['passed']=1
    elif mutation=='factor_bool':report['records'][0]['factor']=True
    elif mutation=='order':report['records'].reverse()
    elif mutation=='status':report['status']='cancelled';report['passed']=True
    elif mutation=='linked':report['linked_artifacts']=['bad']
    elif mutation=='no_result':members.pop('result.json');report['files'].pop('result.json')
    elif mutation in ('row_bool','row_case','aggregate','nonfinite'):
        r=json.loads(members['result.json'])
        if mutation=='row_bool':r['rows'][0]['strain_energy_j']=True
        elif mutation=='row_case':r['rows'][0]['case']='wrong'
        elif mutation=='aggregate':r['passed']=False
        else:r['rows'][0]['strain_energy_j']=float('inf')
        members['result.json']=json.dumps(r).encode();reseal(members);report=json.loads(members['run.json'])
    elif mutation in ('child_case','mixed_runtime'):
        name=report['records'][0]['directory']+'/run.json';r=json.loads(members[name])
        r['request_sha256' if mutation=='child_case' else 'executable_sha256']='f'*64
        members[name]=encoded(r);reseal(members);report=json.loads(members['run.json'])
    members['run.json']=encoded(report)
    with pytest.raises(ValueError):api.inspect_structural_run_snapshot(members)


@pytest.mark.parametrize('raw',[b'{"kind":1,"kind":2}',b'{"x":NaN}',b'[]',b'{"x":1e999}'])
def test_strict_json(raw):
    with pytest.raises(ValueError):api.inspect_structural_project_bytes(raw)


def test_budgets_and_cancel(project_bytes,monkeypatch):
    snap=make_snapshot(project_bytes)
    monkeypatch.setattr(api,'MAX_TOTAL_BYTES',5)
    with pytest.raises(ValueError):api.inspect_structural_run_snapshot(snap)
    with pytest.raises(InterruptedError):api.inspect_structural_run_snapshot(snap,checkpoint=lambda:(_ for _ in ()).throw(InterruptedError()))


def test_failed_partial_record_is_not_upgraded(project_bytes):
    p=StructuralProject.model_validate_json(project_bytes)
    snap={'request.json':project_bytes}
    reseal(snap,dict(schema_version='1.0',kind='structural_project_run',request_sha256=case_digest(p),
        status='cancelled',passed=False,records=[],linked_artifacts=[],oversize_artifacts=[]))
    report=api.inspect_structural_run_snapshot(snap)
    assert report['recorded_status']=='cancelled' and report['recorded_rows']==[]


def test_project_bool_and_envelope_refuse(project_bytes):
    raw=json.loads(project_bytes);raw['timeout_s']=True
    with pytest.raises(ValueError):api.inspect_structural_project_bytes(encoded(raw))
    raw=json.loads(project_bytes);raw['mesh']['nodes']*=20
    with pytest.raises(ValueError,match='envelope'):api.inspect_structural_project_bytes(encoded(raw))


@pytest.mark.parametrize('field,value',[('schema_version',None),('status','failed'),('passed',False),('passed',1),('native_solver_executed',False),('native_solver_completed',None),('error','failed')])
def test_contradictory_completed_child_refused(project_bytes,field,value):
    members=make_snapshot(project_bytes);report=json.loads(members['run.json'])
    name=report['records'][0]['directory']+'/run.json';child=json.loads(members[name])
    if value is None:child.pop(field,None)
    else:child[field]=value
    members[name]=encoded(child);reseal(members)
    with pytest.raises(ValueError,match='child state'):api.inspect_structural_run_snapshot(members)


def test_recorded_row_cannot_contradict_completed_child(project_bytes):
    members=make_snapshot(project_bytes);result=json.loads(members['result.json'])
    result['rows'][0]['passed']=False;result['passed']=False
    members['result.json']=encoded(result)
    report=json.loads(members['run.json']);report['passed']=False;reseal(members,report)
    with pytest.raises(ValueError,match='result row'):api.inspect_structural_run_snapshot(members)


def test_checked_in_native_archive_record_parity():
    # Actual repository fixture, not a mocked writer; this still does not replay physics.
    import zipfile
    path=Path(__file__).parent/'fixtures/structural_project_native/composite.zip'
    if not path.is_file():pytest.skip('Binary native fixture unavailable in scoped cloud snapshot; required on full Windows checkout')
    with zipfile.ZipFile(path) as archive:
        infos=[entry for entry in archive.infolist() if not entry.is_dir()]
        assert len(infos)<=api.MAX_MEMBERS
        assert all(entry.file_size<=api.MAX_FILE_BYTES for entry in infos)
        assert sum(entry.file_size for entry in infos)<=api.MAX_TOTAL_BYTES
        members={entry.filename:archive.read(entry) for entry in infos}
        assert len(members)==len(infos)
    report=api.inspect_structural_run_snapshot(members)
    assert report['captured_integrity']=='passed'
    assert report['recorded_status']=='project_checks_passed'
    assert report['recorded_passed'] is True
    assert report['recorded_completed_cases']==6
    assert report['native_replay']=='not_performed'
    assert report['physical_qualification']=='not_assessed'
