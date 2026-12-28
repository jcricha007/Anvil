"""Manufactured producer records exercise replay; these are not CFD validation."""
import hashlib
import json
import pytest

whisper=pytest.importorskip('whisper.pressure_exchange')

MESH=b'''NDIME= 3
NELEM= 1
10 0 1 2 3 0
NPOIN= 4
0 0 0 0
1 0 0 1
0 1 0 2
0 0 1 3
NMARK= 2
MARKER_TAG= interface
MARKER_ELEMS= 1
5 0 2 1
MARKER_TAG= outer
MARKER_ELEMS= 3
5 0 1 3
5 1 2 3
5 2 0 3
'''


def source(tmp_path, *, conservative=False, initially_converged=False, surface_csv=None):
    from whisper import owned_su2
    from whisper.captured_project_setup import prepare_captured_case
    from whisper.models import ConvergenceCriteria
    terminal=dict(status='completed',return_code=0,elapsed_seconds=1.,timed_out=False,root_exited=True,
                  cleanup_verified=True,output_budget_exceeded=False,executable_unchanged=True)
    runtime=owned_su2.admit_runtime(r'C:\SU2\SU2_CFD.exe','1'*64,
        b'SU2 v8.5.0 "Harrier", The Open-Source CFD Code\nUsage: SU2_CFD.exe [OPTIONS] configfile\n',b'',terminal)
    sha=hashlib.sha256(MESH).hexdigest();project=tmp_path/'project'
    capture=prepare_captured_case(dict(protocol=1,operation_id='wc_patch',mesh_sha256=sha,
        lineage=dict(host_project_id='host',source_id='mesh',source_revision='sha256:'+sha,host_revision='sha256:'+'2'*64),
        settings=dict(confirmed_mesh_frame=True,walls=['interface'],farfield=['outer'])),MESH,project)
    job=tmp_path/'job'
    owned_su2.prepare_owned_run(project,dict(protocol=1,operation_id='run_patch',project_revision=capture['project_revision'],
        capture_revision=capture['capture_revision'],runtime=runtime,timeout_seconds=120,
        criteria=ConvergenceCriteria().model_dump(mode='json')),job)
    run=job/'run';(run/'stdout.log').write_bytes(b'');(run/'stderr.log').write_bytes(b'')
    columns='Inner_Iter,rms[Rho],rms[RhoU],rms[RhoV],rms[RhoW],rms[RhoE],CL,CD,CSF,CMx,CMy,CMz'
    rows=[str(i)+','+','.join([str(-2-i*.25)]*5)+',0,0,0,0,0,0' for i in range(1,31)]
    if initially_converged:
        rows=[str(i)+','+','.join([str(-10+i*.01)]*5)+',0,0,0,0,0,0' for i in range(1,31)]
    (run/'native_case/history.csv').write_text(columns+'\n'+'\n'.join(rows)+'\n')
    (run/'native_case/surface_flow.csv').write_text('Global_Index,x,y,z,Pressure\n0,0,0,0,101325\n1,1,0,0,101325\n2,0,1,0,101325\n')
    if conservative:
        (run/'native_case/surface_flow.csv').write_text('PointID,x,y,z,Density,Momentum_x,Momentum_y,Momentum_z,Energy\n'+
            '\n'.join(f'{i},{x},{y},0,1,10,0,0,253362.5' for i,x,y in [(0,0,0),(1,1,0),(2,0,1)])+'\n')
    if surface_csv is not None:(run/'native_case/surface_flow.csv').write_text(surface_csv)
    owned_su2.finalize_owned_run(job,terminal)
    return run


def test_export_replays_and_detects_pressure_tampering(tmp_path):
    run=source(tmp_path);output=tmp_path/'pressure'
    packet=whisper.export_pressure(run,output,marker='interface',reference_pressure_pa=100325)
    assert whisper.inspect_pressure(output)==packet
    assert packet['triangles']==[[0,1,2]]  # points into fluid, regardless of mesh winding
    packet['absolute_pressure_pa'][0]+=1
    (output/'pressure.json').write_text(json.dumps(packet))
    with pytest.raises(ValueError,match='does not replay'):whisper.inspect_pressure(output)


def test_source_drift_and_wrong_marker_fail(tmp_path):
    run=source(tmp_path)
    with pytest.raises(ValueError,match='wall marker'):
        whisper.export_pressure(run,tmp_path/'wrong',marker='outer',reference_pressure_pa=0)
    (run/'native_case/surface_flow.csv').write_text('changed')
    with pytest.raises(ValueError,match='quality gates'):
        whisper.export_pressure(run,tmp_path/'bad',marker='interface',reference_pressure_pa=0)
    assert not (tmp_path/'bad').exists()


def test_nonfinite_reference_and_extra_bundle_file(tmp_path):
    run=source(tmp_path)
    with pytest.raises(ValueError,match='reference'):
        whisper.export_pressure(run,tmp_path/'nan',marker='interface',reference_pressure_pa=float('nan'))
    output=tmp_path/'pressure';whisper.export_pressure(run,output,marker='interface',reference_pressure_pa=0)
    (output/'untracked').write_text('x')
    with pytest.raises(ValueError,match='members'):whisper.inspect_pressure(output)


def test_conservative_ideal_gas_pressure_and_initial_convergence_policy(tmp_path):
    run=source(tmp_path,conservative=True,initially_converged=True)
    with pytest.raises(ValueError,match='density_residual_drop'):
        whisper.export_pressure(run,tmp_path/'blocked',marker='interface',reference_pressure_pa=100325)
    packet=whisper.export_pressure(run,tmp_path/'allowed',marker='interface',reference_pressure_pa=100325,allow_initially_converged=True)
    assert packet['absolute_pressure_pa']==pytest.approx([101325]*3)
    assert whisper.inspect_pressure(tmp_path/'allowed')==packet


def test_cancellation_removes_partial_export(tmp_path):
    run=source(tmp_path);calls=0
    def checkpoint():
        nonlocal calls
        calls+=1
        if calls==4:raise InterruptedError('Canceled during capture')
    with pytest.raises(InterruptedError):
        whisper.export_pressure(run,tmp_path/'canceled',marker='interface',reference_pressure_pa=0,checkpoint=checkpoint)
    assert not (tmp_path/'canceled').exists()
    assert not list(tmp_path.glob('.pressure-*'))


@pytest.mark.parametrize('csv_text',[
    'PointID,x,y,z,Pressure,pressure\n0,0,0,0,1,2\n',
    'PointID,x,y,z,Pressure\n0,0,0,0,101325,extra\n',
    'PointID,x,y,z,Pressure\n0,0,0,0\n',
])
def test_ambiguous_or_malformed_surface_columns_are_rejected(tmp_path,csv_text):
    run=source(tmp_path,surface_csv=csv_text)
    with pytest.raises(ValueError,match='CSV'):
        whisper.export_pressure(run,tmp_path/'bad',marker='interface',reference_pressure_pa=0)
