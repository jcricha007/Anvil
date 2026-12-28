"""Bounded, portable laminate-section records with recomputed response checks."""
import csv
from hashlib import sha256
from pathlib import Path
import tempfile

from .beam_archives import _bytes, _json, _same
from .composite_laminates import LaminateRequest, analyze_laminate, canonical, request_digest
from .models import CaseError

MAX_REQUEST_BYTES = 1024*1024
MAX_RESULT_BYTES = 4*1024*1024


def read_laminate_request(path):
    return LaminateRequest.model_validate(_json(_bytes(Path(path), MAX_REQUEST_BYTES), 'laminate request'))


def write_laminate_request(request, path):
    request = LaminateRequest.model_validate(request.model_dump(mode='json'))
    raw = canonical(request.model_dump(mode='json'))
    if len(raw) > MAX_REQUEST_BYTES: raise CaseError('Laminate request exceeds 1 MiB.')
    Path(path).write_bytes(raw)


def save_laminate_run(request, output, *, checkpoint=lambda: None):
    request = LaminateRequest.model_validate(request.model_dump(mode='json'))
    result = analyze_laminate(request, checkpoint=checkpoint)
    checkpoint()
    output = Path(output); output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix='laminate-', dir=output))
    write_laminate_request(request, folder/'request.json')
    (folder/'result.json').write_bytes(canonical(result))
    files = {name: sha256((folder/name).read_bytes()).hexdigest() for name in ('request.json', 'result.json')}
    report = dict(schema_version='1.0', kind='composite_laminate_run', passed=True,
        request_sha256=request_digest(request), files=files,
        backend='classical-laminate-section', native_solver_executed=False)
    (folder/'run.pending.json').write_bytes(canonical(report))
    checkpoint()
    (folder/'run.pending.json').replace(folder/'run.json')
    return folder


def read_laminate_run(directory, *, checkpoint=lambda: None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir(): raise CaseError('Select a regular laminate run directory.')
    checkpoint()
    report = _json(_bytes(root/'run.json', 16*1024), 'laminate run')
    if (set(report) != {'schema_version', 'kind', 'passed', 'request_sha256', 'files', 'backend', 'native_solver_executed'}
            or report.get('schema_version') != '1.0' or report.get('kind') != 'composite_laminate_run'
            or report.get('passed') is not True or report.get('native_solver_executed') is not False
            or report.get('backend') != 'classical-laminate-section'
            or not isinstance(report.get('files'), dict) or set(report['files']) != {'request.json', 'result.json'}):
        raise CaseError('Unsupported or incomplete laminate archive.')
    raw_request = _bytes(root/'request.json', MAX_REQUEST_BYTES)
    raw_result = _bytes(root/'result.json', MAX_RESULT_BYTES)
    for name, raw in [('request.json', raw_request), ('result.json', raw_result)]:
        if sha256(raw).hexdigest() != report['files'][name]:
            raise CaseError('Laminate archive checksum mismatch: '+name)
    request = LaminateRequest.model_validate(_json(raw_request, 'laminate request'))
    if report['request_sha256'] != request_digest(request): raise CaseError('Laminate input identity mismatch.')
    result = analyze_laminate(request, checkpoint=checkpoint)
    if not _same(result, _json(raw_result, 'laminate result')):
        raise CaseError('Laminate response does not replay from the retained input.')
    checkpoint()
    return dict(directory=root, request=request, result=result, report=report)


def export_laminate_csv(directory, output, *, checkpoint=lambda: None):
    loaded = read_laminate_run(directory, checkpoint=checkpoint)
    # Export is a derived convenience view. The independent replay above is
    # required even when a result was already displayed in the editor.
    with Path(output).open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['ply', 'face', 'z_m', 'angle_deg', 'epsilon_1', 'epsilon_2', 'gamma_12',
                         'sigma_1_pa', 'sigma_2_pa', 'tau_12_pa', 'sigma_x_pa', 'sigma_y_pa', 'tau_xy_pa'])
        for ply in loaded['result']['plies']:
            checkpoint()
            for face in ply['faces']:
                writer.writerow([ply['ply'], face['face'], face['z_m'], ply['angle_deg'],
                                 *face['strain_12'], *face['stress_12_pa'], *face['stress_xy_pa']])
    return Path(output)
