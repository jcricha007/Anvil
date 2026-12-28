"""Pure bounded captured-byte inspection, not native-output replay or a solve.

Caller supplies immutable bytes captured through its own admitted resource scope.
Hashes prove captured consistency, not producer authenticity or physical validity.
No paths, optional native libraries, solver discovery, or writes are used here.
"""
from collections.abc import Mapping
from hashlib import sha256
import json
import math
import re
from pathlib import PurePosixPath

STRUCTURAL_INSPECTION_PROTOCOL = 1
MAX_FILE_BYTES = 16 * 1024**2
MAX_TOTAL_BYTES = 128 * 1024**2
MAX_MEMBERS = 2000
MAX_PROJECT_NODES = 5000
MAX_PROJECT_ELEMENTS = 2000


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def _json(raw, *, project=False):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_FILE_BYTES:
        raise ValueError('Captured JSON exceeds byte budget')
    def nonfinite(_):
        raise ValueError('Nonfinite JSON value')
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs, parse_constant=nonfinite)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError('Invalid bounded JSON') from exc
    pending = [(value, 0)]; count = 0
    while pending:
        node, depth = pending.pop(); count += 1
        if count > 500000 or depth > 24:
            raise ValueError('JSON complexity exceeds inspection budget')
        if type(node) is dict:
            if len(node) > 30000 or any(type(k) is not str or len(k) > 256 for k in node):
                raise ValueError('Invalid JSON object')
            pending.extend((v, depth+1) for v in node.values())
        elif type(node) is list:
            if len(node) > 48000: raise ValueError('JSON array exceeds bound')
            pending.extend((v, depth+1) for v in node)
        elif type(node) is str:
            if len(node) > 4096: raise ValueError('JSON string exceeds bound')
        elif type(node) is float:
            if not math.isfinite(node): raise ValueError('Nonfinite scalar')
        elif type(node) is int:
            if abs(node) > 10**100: raise ValueError('Integer exceeds bound')
        elif type(node) is bool:
            if project: raise ValueError('Boolean scalar is not admitted in structural project inspection')
        elif node is not None:
            raise ValueError('Unsupported scalar')
    if type(value) is not dict: raise ValueError('Expected JSON object')
    return value


def _project(raw):
    value = _json(raw, project=True)
    if value.get('kind') != 'structural_project' or value.get('schema_version') != '1.0':
        raise ValueError('Expected structural_project schema 1.0')
    mesh = value.get('mesh')
    if (type(mesh) is not dict or type(mesh.get('nodes')) is not list
            or type(mesh.get('tetrahedra')) is not list
            or len(mesh['nodes']) > MAX_PROJECT_NODES
            or len(mesh['tetrahedra']) > MAX_PROJECT_ELEMENTS):
        raise ValueError('Project exceeds explicit 5000-node / 2000-element inspection envelope')
    # Pure native semantic validation; kept off UI thread by the host.
    from .structural_projects import StructuralProject
    return StructuralProject.model_validate(value)


def inspect_structural_project_bytes(raw: bytes):
    from .io import case_digest
    return _summary(_project(raw), raw)


def _summary(p, raw):
    from .io import case_digest
    return dict(protocol=STRUCTURAL_INSPECTION_PROTOCOL, kind='anvil_structural_project_inspection',
        source_sha256=sha256(raw).hexdigest(), project_sha256=case_digest(p),
        record_consistency='passed', native_replay='not_performed', physical_qualification='not_assessed',
        name=p.name, units=p.units, element_type='C3D10', nodes=len(p.mesh.nodes),
        elements=len(p.mesh.tetrahedra), mesh_sha256=p.mesh_sha256,
        bodies=[dict(name=b.name, elements=len(b.elements), material=b.material.model_dump(mode='json')) for b in p.bodies],
        bonds=len(p.bonds), selections=len(p.selections),
        cases=[dict(name=c.name, factors=list(c.factors), boundaries=len(c.boundaries), loads=len(c.loads)) for c in p.cases],
        independent_solves=sum(len(c.factors) for c in p.cases),
        scope='Recorded SI linear elastic C3D10 design; no execution, native replay, remesh transfer or physical qualification.')


def _member_name(name):
    if type(name) is not str or len(name) > 240:
        raise ValueError('Invalid inventory member')
    parts = PurePosixPath(name).parts
    if (not 1 <= len(parts) <= 5 or name != '/'.join(parts)
            or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', p) or p in ('.','..') for p in parts)):
        raise ValueError('Unsafe inventory member')
    # Keep equivalent names unambiguous on Windows too.
    for part in parts:
        if part.endswith(('.', ' ')) or part.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}:
            raise ValueError('Nonportable inventory member')
    return name


def structural_run_inventory(raw: bytes):
    report = _json(raw)
    if (report.get('schema_version') != '1.0' or report.get('kind') != 'structural_project_run'
            or report.get('status') not in ('project_checks_passed','failed','cancelled')
            or type(report.get('passed')) is not bool
            or report.get('linked_artifacts') != [] or report.get('oversize_artifacts') != []):
        raise ValueError('Unsupported or incomplete structural manifest')
    if report['status'] != 'project_checks_passed' and report['passed']:
        raise ValueError('Conflicting recorded completion state')
    files = report.get('files')
    if (type(files) is not dict or not 1 <= len(files) <= MAX_MEMBERS-1
            or 'request.json' not in files or 'run.json' in files):
        raise ValueError('Invalid structural inventory')
    for name, digest in files.items():
        _member_name(name)
        if type(digest) is not str or re.fullmatch('[0-9a-f]{64}', digest) is None:
            raise ValueError('Invalid member digest')
    if len({n.casefold() for n in files}) != len(files):
        raise ValueError('Case-aliased inventory members')
    if type(report.get('request_sha256')) is not str or re.fullmatch('[0-9a-f]{64}', report['request_sha256']) is None:
        raise ValueError('Invalid request digest')
    return report


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def inspect_structural_run_snapshot(members: Mapping[str, bytes], *, checkpoint=lambda: None):
    if not isinstance(members, Mapping) or not 2 <= len(members) <= MAX_MEMBERS:
        raise ValueError('Bounded snapshot required')
    checkpoint()
    raw = members.get('run.json')
    report = structural_run_inventory(raw)
    if set(members) != {'run.json', *report['files']}:
        raise ValueError('Snapshot is missing or has unlisted members')
    total = 0
    for name, data in members.items():
        checkpoint(); _member_name(name)
        if type(data) is not bytes or len(data) > MAX_FILE_BYTES:
            raise ValueError('Member exceeds byte budget')
        total += len(data)
        if total > MAX_TOTAL_BYTES: raise ValueError('Snapshot exceeds total budget')
        if name != 'run.json' and sha256(data).hexdigest() != report['files'][name]:
            raise ValueError('Inventory checksum mismatch')
    model = _project(members['request.json'])
    project = _summary(model, members['request.json'])
    if project['project_sha256'] != report['request_sha256']:
        raise ValueError('Run/project identity mismatch')
    expected = [(c['name'], f) for c in project['cases'] for f in c['factors']]
    records = report.get('records')
    if type(records) is not list or len(records) > len(expected):
        raise ValueError('Invalid recorded case series')
    seen = set(); executables = set()
    from .structural_projects import compile_case
    from .displacement import DisplacementRequest
    from .io import case_digest
    models = [(c, f) for c in model.cases for f in c.factors]
    for index, (record, (name, factor)) in enumerate(zip(records, expected)):
        checkpoint()
        if (type(record) is not dict or set(record) != {'case','factor','directory'}
                or record['case'] != name or not _number(record['factor']) or record['factor'] != factor
                or type(record['directory']) is not str
                or re.fullmatch(r'solves/displacement-[A-Za-z0-9_.-]+', record['directory']) is None
                or record['directory'] in seen):
            raise ValueError('Recorded case order/identity mismatch')
        seen.add(record['directory'])
        for required in ('run.json','request.json'):
            if record['directory']+'/'+required not in members:
                raise ValueError('Recorded child evidence missing')
        child = DisplacementRequest.model_validate(_json(members[record['directory']+'/request.json'], project=True))
        checkpoint()
        case, multiplier = models[index]
        expected_digest = case_digest(compile_case(model,case,multiplier))
        checkpoint()
        child_report = _json(members[record['directory']+'/run.json'])
        if (case_digest(child) != expected_digest or child_report.get('request_sha256') != expected_digest
                or child_report.get('kind') != 'displacement_static_run'):
            raise ValueError('Child request is not bound to its recorded project case')
        if (child_report.get('schema_version') != '1.0'
                or child_report.get('status') != 'physical_checks_passed'
                or any(child_report.get(key) is not True for key in ('passed','native_solver_executed','native_solver_completed'))
                or 'error' in child_report):
            raise ValueError('Recorded completed child state is inconsistent')
        executable = child_report.get('executable_sha256')
        if type(executable) is not str or re.fullmatch('[0-9a-f]{64}',executable) is None:
            raise ValueError('Missing recorded executable identity')
        executables.add(executable)
    if len(executables)>1:raise ValueError('Mixed executable identities in recorded comparison')
    rows = []
    if 'result.json' in members:
        result = _json(members['result.json'])
        if result.get('kind') != 'structural_project_result' or type(result.get('passed')) is not bool:
            raise ValueError('Invalid recorded result')
        raw_rows = result.get('rows')
        if type(raw_rows) is not list or len(raw_rows) != len(records):
            raise ValueError('Recorded result/case mismatch')
        for row, (name, factor) in zip(raw_rows, expected):
            checkpoint()
            if (type(row) is not dict or row.get('case') != name or not _number(row.get('factor'))
                    or row['factor'] != factor or row.get('passed') is not True
                    or type(row.get('checks')) is not dict):
                raise ValueError('Invalid recorded result row')
            scalar_names = ('max_displacement_m','max_ip_von_mises_pa','strain_energy_j',
                'applied_force_work_j','prescribed_reaction_work_j','maximum_principal_strain')
            if any(not _number(row.get(key)) for key in scalar_names):
                raise ValueError('Invalid recorded numerical scalar')
            if any(not _number(v) or v < 0 for v in row['checks'].values()):
                raise ValueError('Invalid recorded check scalar')
            rows.append({key:row[key] for key in ('case','factor','passed',*scalar_names,'checks')})
        if result['passed'] != all(row['passed'] for row in rows):
            raise ValueError('Inconsistent recorded aggregate checks')
        if report['status'] == 'project_checks_passed' and result['passed'] != report['passed']:
            raise ValueError('Recorded result/manifest disagreement')
    if report['status'] == 'project_checks_passed' and (len(records) != len(expected) or 'result.json' not in members):
        raise ValueError('Incomplete recorded completed run')
    checkpoint()
    return dict(protocol=STRUCTURAL_INSPECTION_PROTOCOL,kind='anvil_structural_run_inspection',
        source_sha256=sha256(raw).hexdigest(),project_sha256=report['request_sha256'],
        captured_integrity='passed',native_replay='not_performed',physical_qualification='not_assessed',
        recorded_status=report['status'],recorded_passed=report['passed'],recorded_rows=rows,
        recorded_completed_cases=len(records),expected_cases=len(expected),
        recorded_executable_sha256=next(iter(executables),None),
        captured_files=len(members),captured_bytes=total,project=project,
        scope='Hashes and record associations checked. Native DAT/FRD physics checks are NOT recomputed; all result values/checks are recorded claims, not current qualification.')
