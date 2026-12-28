import json
import os
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.moose_conduction import MooseConduction, audit_field, render_deck, VERSION
from anvil.moose_study import (MooseMeshStudy, validated_study, continuum_errors, summarize,
                               solve_moose_mesh_study, inspect_moose_mesh_study)
from anvil.models import CaseError
from anvil.engineering_runs import new_run, seal_run
from anvil.io import case_digest
from anvil.mystran_native import NativeCheckError


def native_field(c):
    x=np.linspace(0,c.length_m,c.elements+1)
    t=c.left_temperature_k+(c.right_temperature_k-c.left_temperature_k)*x/c.length_m+c.heat_source_w_m3*x*(c.length_m-x)/(2*c.conductivity_w_mk)
    return 'x,temperature\n'+'\n'.join(f'{a:.17g},{b:.17g}' for a,b in zip(x,t))


@pytest.mark.parametrize('updates',[{},dict(length_m=2,conductivity_w_mk=3,heat_source_w_m3=500,area_m2=.02),dict(left_temperature_k=400,right_temperature_k=300)])
def test_analytical_errors_and_rates(updates):
    study=MooseMeshStudy(case=MooseConduction(elements=5,**updates))
    fields=[]
    for i in range(study.levels):
        c=study.case.model_copy(update={'elements':5*2**i})
        result=audit_field(c,native_field(c))
        error=continuum_errors(c,result)
        h=c.length_m/c.elements
        assert error['temperature_rms_k'] == pytest.approx(c.heat_source_w_m3*h*h/(c.conductivity_w_mk*np.sqrt(120)), rel=1e-9)
        assert error['flux_rms_w_m2'] == pytest.approx(c.heat_source_w_m3*h/np.sqrt(12), rel=1e-9)
        fields.append(result)
    result=summarize(study,fields)
    assert result['convergence_qualified']
    assert result['observed_rates']['temperature_rms_k'] == pytest.approx([2,2],abs=1e-8)
    assert result['observed_rates']['flux_rms_w_m2'] == pytest.approx([1,1],abs=1e-8)


@pytest.mark.parametrize('source',[0,1e-12])
def test_roundoff_does_not_claim_convergence(source):
    study=MooseMeshStudy(case=MooseConduction(elements=5,heat_source_w_m3=source))
    fields=[audit_field(c,native_field(c)) for c in [study.case.model_copy(update={'elements':5*2**i}) for i in range(3)]]
    result=summarize(study,fields)
    assert not result['convergence_qualified']
    assert result['status']=='roundoff_limited'


@pytest.mark.parametrize('spec',[{'levels':True},{'levels':1},{'levels':6},{'case':{'elements':251},'levels':3},{'case':{'conductivity_w_mk':0}},{'unknown':1}])
def test_invalid_requests(spec):
    with pytest.raises((CaseError,ValidationError)): validated_study(spec)


@pytest.fixture
def synthetic(monkeypatch):
    import anvil.moose_study as module
    def solve(c,output,**kwargs):
        folder=new_run(c,output,'moose-conduction')
        result=audit_field(c,native_field(c))
        for name,text in {'model.i':render_deck(c),'version.stdout.log':'Application Version: '+VERSION,
                          'solve.stdout.log':'Solve Converged!\nNum Processors: 1\nNum Threads: 1\nMOOSE Version:           git commit ed2a20bfc7',
                          'solution_field_0002.csv':native_field(c),'result.json':json.dumps(result)}.items():
            (folder/name).write_text(text)
        report=dict(kind='moose_conduction_run',passed=True,status='checks_passed',request_sha256=case_digest(c),backend_version=VERSION,
                    native_solver_executed=True,native_solver_completed=True,field_file='solution_field_0002.csv',checks=result['checks'])
        seal_run(folder,report)
        return folder,report
    monkeypatch.setattr(module,'solve_moose_conduction',solve)


def test_study_replay(synthetic,tmp_path):
    folder,report=solve_moose_mesh_study({},tmp_path)
    assert report['completed'] and report['convergence_qualified']
    assert inspect_moose_mesh_study(folder)['result']['convergence_qualified']


@pytest.mark.parametrize('attack',['result','child_hash','duplicate','path','physics','status','child_field','inventory'])
def test_resealed_tampering(synthetic,tmp_path,attack):
    folder,report=solve_moose_mesh_study({},tmp_path)
    if attack=='result':
        p=folder/'result.json'; data=json.loads(p.read_text());data['rows'][0]['temperature_rms_k']+=1;p.write_text(json.dumps(data))
    if attack=='child_hash': report['children'][0]['run_sha256']='0'*64
    if attack=='duplicate': report['children'][1]=report['children'][0]
    if attack=='path': report['children'][0]['path']='../outside'
    if attack=='physics':
        p=folder/'request.json';data=json.loads(p.read_text());data['case']['conductivity_w_mk']=20;p.write_text(json.dumps(data));report['request_sha256']=case_digest(validated_study(data))
    if attack=='status': report['convergence_qualified']=False
    if attack=='child_field':
        p=folder/report['children'][0]['path']/'solution_field_0002.csv';p.write_text('changed')
    seal_run(folder,report)
    if attack=='inventory':
        report['files']['../outside']='0'*64;(folder/'run.json').write_text(json.dumps(report))
    with pytest.raises(CaseError): inspect_moose_mesh_study(folder)


def test_failed_child_retains_failed_study(tmp_path,monkeypatch):
    import anvil.moose_study as module
    def fail(*args,**kwargs): raise RuntimeError('solver failed')
    monkeypatch.setattr(module,'solve_moose_conduction',fail)
    with pytest.raises(NativeCheckError): solve_moose_mesh_study({},tmp_path)
    folder=next(tmp_path.iterdir())
    assert json.loads((folder/'run.json').read_text())['completed'] is False
    with pytest.raises(CaseError): inspect_moose_mesh_study(folder)


def test_cli(synthetic,tmp_path,capsys):
    from anvil.cli import main
    request=tmp_path/'input.json';request.write_text('{}')
    assert main(['solve-moose-mesh-study',str(request),'--output',str(tmp_path/'output')])==0
    folder=json.loads(capsys.readouterr().out)['directory']
    assert main(['inspect-moose-mesh-study',folder])==0
    assert json.loads(capsys.readouterr().out)['result']['convergence_qualified']


@pytest.mark.skipif(not os.environ.get('ANVIL_MOOSE_EXECUTABLE'),reason='optional real MOOSE runtime')
@pytest.mark.parametrize('updates',[{},dict(length_m=2,conductivity_w_mk=3,heat_source_w_m3=500,left_temperature_k=300,right_temperature_k=300),dict(heat_source_w_m3=0)])
def test_native_mesh_study(tmp_path,updates):
    folder,report=solve_moose_mesh_study({'case':dict(elements=5,**updates)},tmp_path)
    result=inspect_moose_mesh_study(folder)['result']
    assert report['completed']
    assert result['convergence_qualified'] == (updates.get('heat_source_w_m3',100)>0)



def test_oversized_child_report_rejected(synthetic,tmp_path):
    folder,report=solve_moose_mesh_study({},tmp_path)
    child=folder/report['children'][0]['path']/'run.json'
    child.write_bytes(b' '*(128*1024+1))
    with pytest.raises(CaseError): inspect_moose_mesh_study(folder)


def test_linked_child_report_rejected(synthetic,tmp_path):
    folder,report=solve_moose_mesh_study({},tmp_path)
    child=folder/report['children'][0]['path']/'run.json'
    target=tmp_path/'external.json';target.write_bytes(child.read_bytes())
    child.unlink()
    try: child.symlink_to(target)
    except OSError: pytest.skip('Platform does not permit symbolic links')
    with pytest.raises(CaseError): inspect_moose_mesh_study(folder)

def test_incorrect_rates_are_not_qualified():
    study=MooseMeshStudy()
    fields=[]
    for i in range(study.levels):
        c=study.case.model_copy(update={'elements':study.case.elements*2**i})
        result=audit_field(c,native_field(c))
        result['temperature_k']=[v+2 for v in result['temperature_k']]
        fields.append(result)
    result=summarize(study,fields)
    assert result['status']=='rates_not_met'
    assert not result['convergence_qualified']


def test_partial_progress_failure_retained(synthetic,tmp_path,monkeypatch):
    import anvil.moose_study as module
    original=module.solve_moose_conduction
    calls=0
    def fail_second(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==2: raise RuntimeError('second solve failed')
        return original(*args,**kwargs)
    monkeypatch.setattr(module,'solve_moose_conduction',fail_second)
    with pytest.raises(NativeCheckError): solve_moose_mesh_study({},tmp_path)
    folder=next(tmp_path.iterdir())
    report=json.loads((folder/'run.json').read_text())
    assert report['completed'] is False and len(report['children'])==1
    assert (folder/report['children'][0]['path']/'run.json').is_file()
    with pytest.raises(CaseError): inspect_moose_mesh_study(folder)
