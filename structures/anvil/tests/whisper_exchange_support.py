"""Manufactured CFD history through real WHISPER capture/export APIs, no solver."""
import hashlib

MESH = b'''NDIME= 3
NELEM= 1
10 0 1 2 3 0
NPOIN= 4
0 0 0 0
1 0 0 1
0 1 0 2
0 0 1 3
NMARK= 2
MARKER_TAG= body
MARKER_ELEMS= 2
5 0 1 2
5 0 1 3
MARKER_TAG= outer
MARKER_ELEMS= 2
5 0 2 3
5 1 2 3
'''


def exported_run(tmp_path, *, malformed=False):
    from whisper import owned_su2
    from whisper.captured_project_setup import prepare_captured_case
    from whisper.bounded_run_evidence import inspect_retained_job
    from whisper.bounded_run_export import export_retained_run
    from whisper.models import ConvergenceCriteria
    terminal = dict(status='completed', return_code=0, elapsed_seconds=1., timed_out=False,
                    root_exited=True, cleanup_verified=True, output_budget_exceeded=False,
                    executable_unchanged=True)
    runtime = owned_su2.admit_runtime(r'C:\SU2\SU2_CFD.exe', '1'*64,
        b'SU2 v8.5.0 "Harrier", The Open-Source CFD Code\nUsage: SU2_CFD.exe [OPTIONS] configfile\n', b'', terminal)
    sha = hashlib.sha256(MESH).hexdigest()
    project = tmp_path/'project'
    capture = prepare_captured_case({'protocol':1, 'operation_id':'wc_fixture', 'mesh_sha256':sha,
        'lineage':{'host_project_id':'host', 'source_id':'mesh', 'source_revision':'sha256:'+sha,
                   'host_revision':'sha256:'+'2'*64},
        'settings':{'confirmed_mesh_frame':True, 'walls':['body'], 'farfield':['outer']}}, MESH, project)
    request = {'protocol':1, 'operation_id':'run_fixture', 'project_revision':capture['project_revision'],
               'capture_revision':capture['capture_revision'], 'runtime':runtime, 'timeout_seconds':300,
               'criteria':ConvergenceCriteria().model_dump(mode='json')}
    job = tmp_path/'job'
    plan = owned_su2.prepare_owned_run(project, request, job)
    (job/'run/stdout.log').write_bytes(b'')
    (job/'run/stderr.log').write_bytes(b'')
    columns = 'Inner_Iter,rms[Rho],rms[RhoU],rms[RhoV],rms[RhoW],rms[RhoE],CL,CD,CSF,CMx,CMy,CMz'
    rows = [str(i)+','+','.join([str(-2-i*.25)]*5)+',.3,.02,.001,.002,.003,.004' for i in range(1,31)]
    (job/'run/native_case/history.csv').write_text('unknown,columns\n1,2\n' if malformed else columns+'\n'+'\n'.join(rows)+'\n')
    result = owned_su2.finalize_owned_run(job, terminal)
    pins = dict(expected_request_sha256=plan['request_sha256'], expected_admission_sha256=plan['admission_sha256'],
                expected_project_revision=request['project_revision'], expected_runtime_sha256='1'*64,
                expected_owner_sha256=result['owner_sha256'], expected_execution_sha256=result['execution_sha256'])
    report = inspect_retained_job(job, **pins)
    output = tmp_path/'export'
    export_retained_run(job, output, dict(protocol=1, expected_source_sha256=report['source_sha256'], **pins))
    return output
