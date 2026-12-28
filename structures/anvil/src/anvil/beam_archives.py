"""Portable native beam-check review with hashes and recomputed nodal checks.

This reader never invokes a solver, imports SolidsPy or uses the recorded
executable path. Checksums provide integrity, not cryptographic authorship.
"""
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import tempfile
from uuid import uuid4

import numpy as np
from pydantic import Field, FiniteFloat

from .beams import BeamCantilever, beam_reference
from .io import case_digest
from .models import CaseError, Record, SolveError
from .mystran_beams import BEAM_TOLERANCE, compare_beam_nodal
from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES, SUPPORTED_VERSION, _parse_nodal_f06

OPTIONAL_PAYLOADS = {'native-elements.json'}
ROOT_PAYLOADS = {'beam.json', 'reference.json', 'model.bdf', 'manifest.json', 'native-nodal.json'}
REQUIRED_FILES = ROOT_PAYLOADS | {'native/model.bdf', 'native/version.stdout.log',
                                 'native/version.stderr.log', 'native/solve.stdout.log', 'native/solve.stderr.log'}
SHA256 = re.compile(r'^[0-9a-f]{64}$')


class BeamNodalResult(Record):
    displacement_6dof: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=201)
    spc_force_6dof: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=201)


@dataclass
class LoadedBeamRun:
    directory: Path
    beam: BeamCantilever
    nodal: BeamNodalResult
    report: dict
    elements: dict | None = None


def _json(raw, label):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise CaseError(f'{label}: duplicate JSON key {key!r}.')
            result[key] = value
        return result
    def invalid(value):
        raise CaseError(f'{label}: nonfinite JSON constant {value}.')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CaseError(f'{label}: expected UTF-8 JSON.') from exc
    if not isinstance(data, dict):
        raise CaseError(f'{label}: expected a JSON object.')
    return data


def _bytes(path, limit=MAX_FILE_BYTES):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise CaseError(f'Missing, linked or oversized beam payload: {path.name}.')
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
    if len(raw) > limit:
        raise CaseError(f'Oversized beam payload: {path.name}.')
    return raw


def _same(left, right, *, absolute=1e-30):
    if isinstance(left, dict):
        return isinstance(right, dict) and left.keys() == right.keys() and all(_same(v, right[k], absolute=absolute) for k, v in left.items())
    if isinstance(left, (list, tuple)):
        return isinstance(right, (list, tuple)) and len(left) == len(right) and all(_same(a, b, absolute=absolute) for a, b in zip(left, right))
    if isinstance(left, (int, float)) and not isinstance(left, bool):
        return isinstance(right, (int, float)) and not isinstance(right, bool) and math.isfinite(right) and math.isclose(left, right, rel_tol=1e-9, abs_tol=absolute)
    return left == right


def read_beam_run(path) -> LoadedBeamRun:
    """Open a passed 013+ beam-check folder or beam-check.json; no runtime needed."""
    path = Path(path)
    if path.is_file():
        if path.name != 'beam-check.json' or path.is_symlink():
            raise CaseError('Choose a beam-check folder or its beam-check.json.')
        path = path.parent
    root = path.resolve(strict=True)
    if not root.is_dir():
        raise CaseError('Choose a beam-check folder.')
    report = _json(_bytes(root/'beam-check.json', 128*1024), 'beam-check.json')
    if (report.get('schema_version') != '1.0' or report.get('kind') != 'mystran_beam_check' or
            report.get('status') != 'beam_check_passed' or report.get('passed') is not True or
            any(report.get(k) is not True for k in ('native_solver_attempted', 'native_solver_executed', 'native_solver_completed')) or
            report.get('native_version') != SUPPORTED_VERSION or report.get('supported_version') != SUPPORTED_VERSION or
            type(report.get('native_process_exit_code')) is not int or report['native_process_exit_code'] != 0 or
            report.get('tolerance_relative') != BEAM_TOLERANCE or report.get('oversize_artifacts') != [] or 'error' in report or
            report.get('scope') != 'straight_cantilever_nodal_bending_benchmark'):
        raise CaseError('Only a completed, passing MYSTRAN 19 beam nodal check can be reviewed.')
    if not isinstance(report.get('application_version'), str) or not report['application_version']:
        raise CaseError('Beam report is missing its application version.')
    for key in ('beam_sha256', 'executable_sha256'):
        if not isinstance(report.get(key), str) or not SHA256.fullmatch(report[key]):
            raise CaseError(f'Beam report has an invalid {key}.')
    files = report.get('files')
    if not isinstance(files, dict) or not REQUIRED_FILES <= files.keys() or len(files) > 256:
        raise CaseError('Beam report has an incomplete or oversized file inventory.')
    f06_names = [name for name in files if isinstance(name, str) and name.lower() == 'native/model.f06']
    if len(f06_names) != 1:
        raise CaseError('Beam report must identify exactly one native model.F06.')
    if (root/'native').is_symlink() or not (root/'native').is_dir():
        raise CaseError('Native output directory must be a regular directory.')
    payloads, total = {}, 0
    needed = ROOT_PAYLOADS | OPTIONAL_PAYLOADS | {f06_names[0], 'native/model.bdf', 'native/version.stdout.log'}
    for name, digest in files.items():
        parts = PurePosixPath(name).parts if isinstance(name, str) else ()
        if name not in ROOT_PAYLOADS | OPTIONAL_PAYLOADS and not (len(parts) == 2 and parts[0] == 'native' and
                re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', parts[1]) and name == '/'.join(parts)):
            raise CaseError(f'Unsupported beam payload path: {name!r}.')
        if not isinstance(digest, str) or not SHA256.fullmatch(digest):
            raise CaseError(f'Invalid SHA-256 for {name}.')
        raw = _bytes(root/name)
        total += len(raw)
        if total > MAX_WORK_BYTES:
            raise CaseError('Beam payloads exceed the total read budget.')
        if hashlib.sha256(raw).hexdigest() != digest:
            raise CaseError(f'Checksum mismatch for {name}; the beam run has changed.')
        if name in needed:
            payloads[name] = raw
    beam = BeamCantilever.model_validate(_json(payloads['beam.json'], 'beam.json'))
    if case_digest(beam) != report['beam_sha256']:
        raise CaseError('Beam report does not identify the archived recipe.')
    nodal = BeamNodalResult.model_validate(_json(payloads['native-nodal.json'], 'native-nodal.json'))
    try:
        parsed = _parse_nodal_f06(payloads[f06_names[0]].decode('ascii'), beam.elements+1)
    except (UnicodeDecodeError, SolveError) as exc:
        raise CaseError(f'Archived native F06 is invalid: {exc}') from exc
    if any(not np.array_equal(np.asarray(parsed[k]), np.asarray(getattr(nodal, k))) for k in parsed):
        raise CaseError('Archived nodal JSON differs from the verified native F06.')
    if payloads['model.bdf'] != payloads['native/model.bdf']:
        raise CaseError('Archived source and executed beam decks differ.')
    if ('$ beam_sha256='+report['beam_sha256']+'\n').encode('ascii') not in payloads['model.bdf']:
        raise CaseError('Archived beam deck does not identify its source recipe.')
    source = _json(payloads['manifest.json'], 'manifest.json')
    if (source.get('kind') != 'mystran_beam_export' or source.get('schema_version') != '1.0' or
            source.get('beam_sha256') != report['beam_sha256'] or
            source.get('application_version') != report['application_version'] or
            source.get('status') != 'export_only' or source.get('native_solver_executed') is not False or
            source.get('files') != {key: files[key] for key in ('beam.json', 'reference.json', 'model.bdf')}):
        raise CaseError('Archived beam input manifest does not match the checked inputs.')
    reference = _json(payloads['reference.json'], 'reference.json')
    expected = beam_reference(beam)
    for key in ('kind', 'theory', 'nodes_m', 'displacement_6dof', 'spc_force_6dof', 'strain_energy_j', 'section'):
        if not _same(expected[key], reference.get(key)):
            raise CaseError(f'Archived beam reference {key} does not match its recipe.')
    if not re.search(rb'\bMYSTRAN\s+Version\s+19\.0\.0\b', payloads['native/version.stdout.log'], re.IGNORECASE):
        raise CaseError('Archived version probe does not match the beam report.')
    checks, energy = compare_beam_nodal(beam, nodal.model_dump())
    if not all(v <= BEAM_TOLERANCE for v in checks.values()) or not _same(checks, report.get('checks'), absolute=1e-12):
        raise CaseError('Archived beam checks do not reproduce a passing nodal comparison.')
    if not _same(energy, report.get('external_work_energy_j')):
        raise CaseError('Archived external work differs from the nodal data.')
    elements = None
    if 'native-elements.json' in files or 'element_checks' in report:
        from .beam_elements import parse_beam_elements,recover_beam_elements,ELEMENT_TOLERANCE
        if 'native-elements.json' not in payloads or report.get('element_tolerance_relative')!=ELEMENT_TOLERANCE:raise CaseError('Incomplete beam element recovery record.')
        elements,element_checks=recover_beam_elements(beam,parse_beam_elements(payloads[f06_names[0]].decode('ascii'),beam.elements))
        if not _same(elements,_json(payloads['native-elements.json'],'native-elements.json')) or not _same(element_checks,report.get('element_checks'),absolute=1e-12) or not all(v<=ELEMENT_TOLERANCE for v in element_checks.values()):raise CaseError('Saved beam section checks do not reproduce.')
    return LoadedBeamRun(root, beam, nodal, report, elements)


def _write_payload(path, raw):
    path.write_bytes(raw)


def export_beam_run(source, root='runs'):
    """Copy a verified check to a unique portable folder, preserving native audit."""
    # Revalidate the files even if a caller holds an older LoadedBeamRun object.
    loaded = read_beam_run(source.directory if isinstance(source, LoadedBeamRun) else source)
    parent = Path(root).resolve(); parent.mkdir(parents=True, exist_ok=True)
    name = f'beam-run-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")}-{uuid4().hex[:8]}'
    destination = parent/name
    with tempfile.TemporaryDirectory(prefix='.beam-run-', dir=parent) as temporary:
        stage = Path(temporary)
        total = 0
        for relative in [*loaded.report['files'], 'beam-check.json']:
            target = stage/relative; target.parent.mkdir(parents=True, exist_ok=True)
            raw = _bytes(loaded.directory/relative, 128*1024 if relative == 'beam-check.json' else MAX_FILE_BYTES)
            if relative != 'beam-check.json':
                total += len(raw)
                if total > MAX_WORK_BYTES or hashlib.sha256(raw).hexdigest() != loaded.report['files'][relative]:
                    raise CaseError('Beam source changed while copying or exceeded the size budget.')
            _write_payload(target, raw)
        read_beam_run(stage)
        if destination.exists():
            raise CaseError('Portable beam destination already exists.')
        stage.rename(destination)
    return destination


def export_beam_csv(source, path, *, overwrite=False):
    loaded = read_beam_run(source.directory if isinstance(source, LoadedBeamRun) else source)
    path = Path(path)
    if path.suffix.lower() != '.csv' or path.resolve().is_relative_to(loaded.directory):
        raise CaseError('Save the node CSV outside the verified run folder, using a .csv filename.')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w' if overwrite else 'x', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['node', 'x_m', 'y_m', 'ux_m', 'uy_m', 'uz_m', 'rx_rad', 'ry_rad', 'rz_rad',
                         'reaction_fx_n', 'reaction_fy_n', 'reaction_fz_n', 'reaction_mx_nm', 'reaction_my_nm', 'reaction_mz_nm'])
        for i, (xy, u, r) in enumerate(zip(loaded.beam.nodes_m(), loaded.nodal.displacement_6dof, loaded.nodal.spc_force_6dof)):
            writer.writerow([i, *xy, *u, *r])
    return path


def export_beam_elements_csv(source,path,*,overwrite=False):
    loaded=read_beam_run(source.directory if isinstance(source,LoadedBeamRun) else source)
    path=Path(path)
    if loaded.elements is None:raise CaseError('This run has nodal results only; rerun with element recovery enabled.')
    if path.suffix.lower()!='.csv' or path.resolve().is_relative_to(loaded.directory):raise CaseError('Save an element CSV outside the verified folder.')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w' if overwrite else 'x',encoding='utf-8',newline='') as stream:
        w=csv.writer(stream);w.writerow(['element',*loaded.elements['force_columns'],*[f'sigma_{end}_{corner}_pa' for end in ['A','B'] for corner in ['C','D','E','F']]])
        for i,(f,s) in enumerate(zip(loaded.elements['engineering_forces'],loaded.elements['normal_stress_pa'])):w.writerow([i,*f,*s[0],*s[1]])
    return path
