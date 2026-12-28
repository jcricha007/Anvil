import csv
import io
import json
import os
from pathlib import Path
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.moose_conduction import MooseConduction, validated_case, render_deck, audit_field, solve_moose_conduction, inspect_moose_conduction
from anvil.models import CaseError


def field(c, delta=0):
    x=np.linspace(0,c.length_m,c.elements+1)
    t=c.left_temperature_k+(c.right_temperature_k-c.left_temperature_k)*x/c.length_m+c.heat_source_w_m3*x*(c.length_m-x)/(2*c.conductivity_w_mk)
    t[len(t)//2]+=delta
    return 'x,temperature\n'+'\n'.join(f'{a:.17g},{b:.17g}' for a,b in zip(x,t))


@pytest.mark.parametrize('updates',[{},dict(heat_source_w_m3=0),dict(left_temperature_k=0,right_temperature_k=0),dict(length_m=2,area_m2=.03,conductivity_w_mk=2,heat_source_w_m3=120)])
def test_exact_field(updates):
    c=MooseConduction(**updates)
    result=audit_field(c,field(c))
    assert result['passed']
    assert sum(result['boundary_heat_input_w']) == pytest.approx(-result['generated_heat_w'], abs=1e-8)


def test_corrupt_field_fails():
    c=MooseConduction()
    assert not audit_field(c,field(c,1))['passed']
    with pytest.raises(CaseError): audit_field(c,'x,temperature\n0,nan')
    with pytest.raises(CaseError): audit_field(c,field(c).replace('0,300','1,300'))


@pytest.mark.parametrize('updates',[dict(elements=True),dict(elements=1),dict(conductivity_w_mk=0),dict(length_m=float('inf')),dict(heat_source_w_m3=-1),dict(transient=True)])
def test_invalid_input(updates):
    with pytest.raises((CaseError,ValidationError)): validated_case(updates)


def test_deck_and_limits():
    c=MooseConduction(conductivity_w_mk=2,heat_source_w_m3=10)
    assert 'value = 5' in render_deck(c)
    with pytest.raises(CaseError): validated_case(dict(length_m=1e6,heat_source_w_m3=1e9))
    with pytest.raises(CaseError): solve_moose_conduction(c,timeout_s=0)
    with pytest.raises(CaseError): solve_moose_conduction(c,executable='/missing/moose-opt')


def test_cli_registered(capsys):
    from anvil.cli import main
    with pytest.raises(SystemExit) as exc: main(['solve-moose-conduction','--help'])
    assert exc.value.code==0
    assert '--executable' in capsys.readouterr().out


@pytest.mark.skipif(not os.environ.get('ANVIL_MOOSE_EXECUTABLE'),reason='optional real MOOSE runtime')
@pytest.mark.parametrize('updates',[{},dict(heat_source_w_m3=0,left_temperature_k=400,right_temperature_k=300,elements=10),dict(length_m=2,area_m2=.02,heat_source_w_m3=500,conductivity_w_mk=3,left_temperature_k=300,right_temperature_k=300,elements=40)])
def test_native_run_replay_and_tampering(tmp_path, updates):
    folder,report=solve_moose_conduction(MooseConduction(**updates),tmp_path)
    assert report['passed'] and report['native_solver_completed']
    assert inspect_moose_conduction(folder)['result']['passed']
    result=folder/'result.json'
    data=json.loads(result.read_text());data['temperature_k'][1]+=1
    result.write_text(json.dumps(data))
    with pytest.raises(CaseError): inspect_moose_conduction(folder)

@pytest.fixture
def synthetic_archive(tmp_path):
    from anvil.engineering_runs import new_run, seal_run
    from anvil.io import case_digest
    from anvil.moose_conduction import VERSION
    c=MooseConduction()
    folder=new_run(c,tmp_path,'fixture')
    for name,text in {'model.i':render_deck(c), 'version.stdout.log':'Application Version: '+VERSION,
                      'solve.stdout.log':'Solve Converged!\nNum Processors: 1\nNum Threads: 1\nMOOSE Version:           git commit ed2a20bfc7', 'solution_field_0002.csv':field(c),
                      'result.json':json.dumps(audit_field(c,field(c)))}.items():
        (folder/name).write_text(text)
    report=dict(kind='moose_conduction_run',passed=True,status='checks_passed',request_sha256=case_digest(c),backend_version=VERSION,
                native_solver_executed=True,native_solver_completed=True,field_file='solution_field_0002.csv',checks=audit_field(c,field(c))['checks'])
    seal_run(folder,report)
    return folder,report


@pytest.mark.parametrize('attack',['deck','field','version','completion','path','status'])
def test_resealed_archive_rejected(synthetic_archive,attack):
    from anvil.engineering_runs import seal_run
    folder,report=synthetic_archive
    assert inspect_moose_conduction(folder)['result']['passed']
    if attack=='deck': (folder/'model.i').write_text('different input')
    if attack=='field': (folder/'solution_field_0002.csv').write_text(field(MooseConduction(),2))
    if attack=='version': (folder/'version.stdout.log').write_text('unqualified')
    if attack=='completion': (folder/'solve.stdout.log').write_text('Solve failed')
    if attack=='status': report['native_solver_executed']=False
    seal_run(folder,report)
    if attack=='path':
        report['files']['../outside']='0'*64
        (folder/'run.json').write_text(json.dumps(report))
    with pytest.raises(CaseError): inspect_moose_conduction(folder)


def test_native_failure_retains_failed_archive(tmp_path,monkeypatch):
    import anvil.moose_conduction as module
    from anvil.mystran_native import NativeCheckError
    def fail(*args,**kwargs): raise RuntimeError('native launch failed')
    monkeypatch.setattr(module,'_paired',fail)
    import sys
    with pytest.raises(NativeCheckError): solve_moose_conduction(MooseConduction(),tmp_path,executable=sys.executable)
    report=json.loads(next(tmp_path.glob('*/run.json')).read_text())
    assert not report['passed'] and report['status']=='failed'
    assert 'native launch failed' in report['error']
