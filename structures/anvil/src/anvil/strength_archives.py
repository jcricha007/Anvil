"""Portable assessments retain, independently replay and bind their source archive."""
import csv
import json
from pathlib import Path
import shutil
from uuid import uuid4

from .beam_archives import _bytes, _json, _same
from .models import CaseError
from .pressure_campaign_archives import inventory, _member
from .strength_models import StrengthRequest, assess_strength, digest
from .strength_sources import read_strength_source

MAX_SOURCE_FILES = 512


def _write(path, value):
    path.write_bytes((json.dumps(value, indent=2, allow_nan=False)+'\n').encode('utf-8'))


def read_strength_request(path):
    return StrengthRequest.model_validate(_json(_bytes(Path(path), 2*1024**2), 'strength request'))


def write_strength_request(request, path):
    checked = StrengthRequest.model_validate(request.model_dump(mode='json'))
    _write(Path(path), checked.model_dump(mode='json'))


def save_strength_run(request, source_directory, output, *, checkpoint=lambda: None):
    request = StrengthRequest.model_validate(request.model_dump(mode='json'))
    source = Path(source_directory)
    # Inventory checks ancestors and members for symlinks/reparse points before resolution.
    before = inventory(source, max_files=MAX_SOURCE_FILES, checkpoint=checkpoint)
    src, parent = source.resolve(), Path(output).resolve()
    if parent == src or src in parent.parents:
        raise CaseError('Save the assessment outside the checked source archive.')
    original = read_strength_source(request.source_kind, source, checkpoint=checkpoint)
    assess_strength(request, original, checkpoint=checkpoint)
    if inventory(source, max_files=MAX_SOURCE_FILES, checkpoint=checkpoint) != before:
        raise CaseError('Strength source changed during independent replay.')
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / ('.strength-stage-'+uuid4().hex)
    stage.mkdir()
    try:
        (stage/'source').mkdir()
        for name, expected in before.items():
            checkpoint()
            actual = _member(source/name, destination=stage/'source'/name, checkpoint=checkpoint)
            if actual != expected: raise CaseError('Strength source changed while capturing evidence.')
        if inventory(source, max_files=MAX_SOURCE_FILES, checkpoint=checkpoint) != before:
            raise CaseError('Strength source membership changed while capturing evidence.')
        retained = read_strength_source(request.source_kind, stage/'source', checkpoint=checkpoint)
        result = assess_strength(request, retained, checkpoint=checkpoint)
        _write(stage/'request.json', request.model_dump(mode='json'))
        _write(stage/'result.json', result)
        members = inventory(stage, max_files=MAX_SOURCE_FILES+2, checkpoint=checkpoint)
        report = dict(schema_version='1.0', kind='strength_assessment_run',
            status='replayed_assessment', source_physical_checks_passed=True,
            request_sha256=digest(request.model_dump(mode='json')),
            source_case_sha256=retained.case_sha256, source_evidence_sha256=retained.evidence_sha256,
            files=members)
        _write(stage/'run.json', report)
        read_strength_run(stage, checkpoint=checkpoint)
        checkpoint()
        destination = parent/('strength-'+uuid4().hex[:12])
        stage.rename(destination)
        return destination
    finally:
        if stage.exists():
            if stage.resolve().parent != parent: raise CaseError('Invalid strength staging cleanup path.')
            shutil.rmtree(stage)


def read_strength_run(directory, *, checkpoint=lambda: None):
    root = Path(directory)
    members = inventory(root, max_files=MAX_SOURCE_FILES+3, checkpoint=checkpoint)
    report = _json(_bytes(root/'run.json', 256*1024), 'strength run')
    keys = {'schema_version', 'kind', 'status', 'source_physical_checks_passed',
            'request_sha256', 'source_case_sha256', 'source_evidence_sha256', 'files'}
    if (set(report) != keys or report['schema_version'] != '1.0'
            or report['kind'] != 'strength_assessment_run' or report['status'] != 'replayed_assessment'
            or report['source_physical_checks_passed'] is not True):
        raise CaseError('Incomplete or unsupported strength assessment archive.')
    members.pop('run.json', None)
    if members != report['files'] or not {'request.json', 'result.json', 'source/run.json'} <= members.keys():
        raise CaseError('Strength archive inventory/checksum mismatch.')
    if any(name not in {'request.json', 'result.json'} and not name.startswith('source/') for name in members):
        raise CaseError('Unexpected strength archive payload.')
    request = read_strength_request(root/'request.json')
    if request.model_dump(mode='json') != _json(_bytes(root/'request.json', 2*1024**2), 'request'):
        raise CaseError('Strength request must retain the complete explicit schema.')
    source = read_strength_source(request.source_kind, root/'source', checkpoint=checkpoint)
    result = assess_strength(request, source, checkpoint=checkpoint)
    if (report['request_sha256'] != result['request_sha256']
            or report['source_case_sha256'] != source.case_sha256
            or report['source_evidence_sha256'] != source.evidence_sha256
            or not _same(result, _json(_bytes(root/'result.json', 16*1024**2), 'strength result'), absolute=0)):
        raise CaseError('Strength assessment does not reproduce from source evidence and authored cards.')
    checkpoint()
    return dict(directory=root, request=request, result=result, source=source, report=report)


def export_strength_csv(directory, path, *, checkpoint=lambda: None):
    loaded = read_strength_run(directory, checkpoint=checkpoint)
    root, target = Path(directory).resolve(), Path(path).resolve()
    if target == root or root in target.parents:
        raise CaseError('Export outside the immutable assessment archive.')
    fields = ['material_id', 'criterion', 'allowable_pa', 'factored_demand_pa', 'utilization',
              'reserve_factor', 'margin', 'threshold_total_load_factor', 'reserve_factor_state',
              'location', 'source_stress_pa', 'qualification', 'qualification_basis',
              'allowable_source', 'allowable_revision']
    checkpoint()
    with target.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['source_case_sha256', 'source_evidence_sha256',
            'assessment_sha256', 'load_factor', 'environment', *fields])
        writer.writeheader()
        for row in loaded['result']['criteria']:
            checkpoint()
            data = dict(row)
            for key in ('location', 'source_stress_pa'): data[key] = json.dumps(data[key], sort_keys=True)
            data.update(source_case_sha256=loaded['source'].case_sha256,
                source_evidence_sha256=loaded['source'].evidence_sha256,
                assessment_sha256=loaded['result']['request_sha256'],
                load_factor=loaded['request'].load_factor,
                environment=json.dumps(loaded['result']['environment'], sort_keys=True))
            # Free-text provenance may be opened by spreadsheet software. Keep
            # formula-looking text inert; exact original text remains in JSON.
            data = {key: "'"+value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@'))
                    else value for key, value in data.items()}
            writer.writerow(data)
    return target


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--request', type=Path)
    action.add_argument('--inspect', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--output', type=Path, default=Path('runs'))
    parser.add_argument('--csv', type=Path)
    args = parser.parse_args()
    if args.inspect:
        loaded = read_strength_run(args.inspect)
        print(json.dumps(loaded['result'], indent=2))
        if args.csv: export_strength_csv(args.inspect, args.csv)
    else:
        if args.source is None: parser.error('--source is required with --request')
        print(save_strength_run(read_strength_request(args.request), args.source, args.output))


if __name__ == '__main__': main()
