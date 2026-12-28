from copy import deepcopy
from pathlib import Path
from hashlib import sha256
import json
import pytest
from anvil import scoped_structural_preparation as api
from anvil.scoped_structural_inspection import inspect_structural_project_bytes

@pytest.fixture
def raw():return (Path(__file__).parents[1]/'examples/structural-project.json').read_bytes()


def test_roundtrip_and_explicit_edits_preserve_mesh(raw,monkeypatch):
    initial=api.inspect_editable_project_bytes(raw);settings=deepcopy(initial['settings'])
    settings['name']='Explicit model';settings['cases'][0]['factors']=[0.25,0.75]
    first=next(iter(settings['materials']));settings['materials'][first]['young_modulus_pa']*=1.1
    before=deepcopy(settings)
    def forbidden(*a,**kw):raise AssertionError('No external side effect or deck render')
    import subprocess
    import anvil.displacement as d
    monkeypatch.setattr(subprocess,'Popen',forbidden);monkeypatch.setattr(d,'render_displacement_deck',forbidden)
    monkeypatch.setattr(Path,'read_bytes',forbidden);monkeypatch.setattr(Path,'write_bytes',forbidden)
    result=api.prepare_structural_project_bytes(raw,settings)
    assert settings==before and result['solver_executed'] is False
    assert result['physical_qualification']=='not_assessed'
    assert result['source_sha256']==sha256(raw).hexdigest()
    assert result['project_bytes_sha256']==sha256(result['project_bytes']).hexdigest()
    original=json.loads(raw);new=json.loads(result['project_bytes'])
    for key in ('mesh','mesh_sha256','selections','bonds'):assert new[key]==original[key]
    assert new['name']=='Explicit model' and new['cases'][0]['factors']==[0.25,0.75]
    assert inspect_structural_project_bytes(result['project_bytes'])['record_consistency']=='passed'

@pytest.mark.parametrize('change',['extra','missing','body','bool','nan','no_cases','factor_order','unknown_selection','pressure_and_force','overlap','zero_excitation','material','huge'])
def test_bad_settings_refused(raw,change):
    s=api.inspect_editable_project_bytes(raw)['settings'];body=next(iter(s['materials']))
    if change=='extra':s['mesh']={}
    elif change=='missing':s.pop('cases')
    elif change=='body':s['materials']['unknown']=s['materials'][body]
    elif change=='bool':s['timeout_s']=True
    elif change=='nan':s['timeout_s']=float('nan')
    elif change=='no_cases':s['cases']=[]
    elif change=='factor_order':s['cases'][0]['factors']=[1,0.5]
    elif change=='unknown_selection':s['cases'][0]['boundaries'][0]['selection']='missing'
    elif change=='pressure_and_force':next(c for c in s['cases'] if c['loads'])['loads'][0].update(pressure_pa=2,total_force_n=[1,0,0])
    elif change=='overlap':s['cases'][0]['boundaries'].append(dict(s['cases'][0]['boundaries'][0],name='Duplicate'))
    elif change=='zero_excitation':
        s['cases']=s['cases'][:1];s['cases'][0]['loads']=[]
        for boundary in s['cases'][0]['boundaries']:boundary['displacement_m']=[0 if v is not None else None for v in boundary['displacement_m']]
    elif change=='material':s['materials'][body]['young_modulus_pa']=-1
    else:s['name']='x'*70000
    with pytest.raises(ValueError):api.prepare_structural_project_bytes(raw,s)


def test_cancellation_is_checked_between_validation_and_cases(raw):
    s=api.inspect_editable_project_bytes(raw)['settings'];calls=[]
    def checkpoint():
        calls.append(1)
        if len(calls)==6:raise InterruptedError('cancel')
    with pytest.raises(InterruptedError):api.prepare_structural_project_bytes(raw,s,checkpoint=checkpoint)
    assert len(calls)==6
