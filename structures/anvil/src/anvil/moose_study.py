"""Native MOOSE refinement with continuum field errors, not just nodal error."""
import json
import hashlib
import math
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .beam_archives import _bytes, _same
from .engineering_runs import new_run, seal_run
from .io import case_digest
from .models import CaseError
from .moose_conduction import MooseConduction, validated_case, solve_moose_conduction, inspect_moose_conduction
from .mystran_native import NativeCheckError, _hash, MAX_FILE_BYTES, MAX_WORK_BYTES


class MooseMeshStudy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    case: MooseConduction = Field(default_factory=lambda: MooseConduction(elements=5))
    levels: int = Field(default=3, ge=2, le=5, strict=True)


def validated_study(request):
    study = MooseMeshStudy.model_validate(request)
    validated_case(study.case)
    if study.case.elements * 2 ** (study.levels - 1) > 1000:
        raise CaseError("The finest MOOSE study mesh exceeds 1000 elements.")
    return study


def continuum_errors(case, result):
    """Exact three-point Gaussian integration of squared linear/quadratic errors.

    Norms are RMS over length, with physical units K and W/m2 respectively.
    Flux is recovered from the native nodal field, not a separate native output.
    """
    c = validated_case(case)
    x = np.asarray(result['x_m'], dtype=float)
    t = np.asarray(result['temperature_k'], dtype=float)
    if (len(x) != c.elements + 1 or t.shape != x.shape or not np.isfinite(t).all()
            or not np.allclose(x, np.linspace(0, c.length_m, c.elements + 1), rtol=1e-10, atol=c.length_m*1e-12)):
        raise CaseError("Invalid study field.")
    z, weights = np.polynomial.legendre.leggauss(3)
    local = (z + 1) / 2
    points = x[:-1, None] + np.diff(x)[:, None] * local
    interpolated = t[:-1, None] * (1 - local) + t[1:, None] * local
    exact_t = (c.left_temperature_k + (c.right_temperature_k-c.left_temperature_k)*points/c.length_m
               + c.heat_source_w_m3*points*(c.length_m-points)/(2*c.conductivity_w_mk))
    flux = -c.conductivity_w_mk*np.diff(t)/np.diff(x)
    exact_q = (-c.conductivity_w_mk*(c.right_temperature_k-c.left_temperature_k)/c.length_m
               - c.heat_source_w_m3*(c.length_m-2*points)/2)
    def rms(delta):
        return float(np.sqrt(np.sum(np.diff(x)[:, None]*weights*delta**2/2)/c.length_m))
    return dict(elements=c.elements, temperature_rms_k=rms(interpolated-exact_t),
                flux_rms_w_m2=rms(flux[:, None]-exact_q))


def summarize(study, fields):
    rows = []
    for i, result in enumerate(fields):
        c = study.case.model_copy(update={'elements': study.case.elements * 2**i})
        rows.append(continuum_errors(c, result))
    if len(rows) != study.levels:
        raise CaseError("Study level count mismatch.")
    # Tiny errors cannot support reliable observed convergence rates.
    c = study.case
    temperature_floor = 1e-10 * max(1, c.left_temperature_k, c.right_temperature_k,
                                  c.heat_source_w_m3*c.length_m**2/c.conductivity_w_mk)
    flux_floor = 1e-10 * max(1, abs(c.conductivity_w_mk*(c.right_temperature_k-c.left_temperature_k)/c.length_m),
                           c.heat_source_w_m3*c.length_m)
    rates = {}
    for key, floor in [('temperature_rms_k', temperature_floor), ('flux_rms_w_m2', flux_floor)]:
        rates[key] = [math.log2(a[key]/b[key]) if min(a[key], b[key]) > floor else None
                      for a, b in zip(rows, rows[1:])]
    qualified = (all(v is not None and abs(v-2) <= .05 for v in rates['temperature_rms_k'])
                 and all(v is not None and abs(v-1) <= .05 for v in rates['flux_rms_w_m2']))
    resolved = all(v is not None for values in rates.values() for v in values)
    return dict(kind='moose_mesh_study_result', rows=rows, observed_rates=rates,
                convergence_qualified=qualified,
                status='expected_rates_observed' if qualified else ('rates_not_met' if resolved else 'roundoff_limited'),
                scope='uniform_1d_steady_constant_source_conduction',
                warnings=['Only this bounded analytical problem is qualified; not arbitrary geometry or physics.',
                          'Flux is recovered from the native nodal temperature gradient.',
                          'Zero/tiny source or roundoff-limited errors do not qualify convergence rates.'])


def solve_moose_mesh_study(request, output='runs', *, executable=None, timeout_s=120):
    study = validated_study(request)
    if not math.isfinite(timeout_s) or not 1 <= timeout_s <= 600:
        raise CaseError('Timeout must be 1..600 seconds per native solve.')
    folder = new_run(study, output, 'moose-mesh-study')
    report = dict(kind='moose_mesh_study_run', status='failed', completed=False,
                  request_sha256=case_digest(study), children=[])
    try:
        fields = []
        for i in range(study.levels):
            c = study.case.model_copy(update={'elements': study.case.elements * 2**i})
            child, _ = solve_moose_conduction(c, folder/'levels', executable=executable, timeout_s=timeout_s)
            fields.append(inspect_moose_conduction(child)['result'])
            report['children'].append(dict(path=child.relative_to(folder).as_posix(), run_sha256=_hash(child/'run.json')))
        result = summarize(study, fields)
        (folder/'result.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        report.update(completed=True, status=result['status'], convergence_qualified=result['convergence_qualified'])
        return folder, report
    except Exception as exc:
        report['error'] = str(exc)
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_run(folder, report)


def inspect_moose_mesh_study(directory):
    root = Path(directory)
    if root.is_symlink() or any(p.is_symlink() for p in root.parents):
        raise CaseError('Linked study archive.')
    report = json.loads(_bytes(root/'run.json', 256*1024))
    if (report.get('kind') != 'moose_mesh_study_run' or report.get('completed') is not True
            or report.get('oversize_artifacts') != []):
        raise CaseError('Select a completed MOOSE study.')
    files = report.get('files')
    if not isinstance(files, dict) or not {'request.json', 'result.json'} <= files.keys() or len(files) > 160:
        raise CaseError('Incomplete study inventory.')
    import re
    total = 0
    for name, digest in files.items():
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', name) or any(p in ('.', '..') for p in name.split('/')):
            raise CaseError('Unsafe study artifact path.')
        path = root/name
        if path.is_symlink() or any(p.is_symlink() for p in path.parents):
            raise CaseError('Linked study artifact.')
        total += len(_bytes(path, MAX_FILE_BYTES))
        if total > MAX_WORK_BYTES or _hash(path) != digest:
            raise CaseError('Study checksum or size mismatch.')
    study = validated_study(json.loads(_bytes(root/'request.json', 128*1024)))
    if case_digest(study) != report.get('request_sha256'):
        raise CaseError('Study request mismatch.')
    children = report.get('children')
    if not isinstance(children, list) or len(children) != study.levels:
        raise CaseError('Study children mismatch.')
    fields, seen = [], set()
    for i, child in enumerate(children):
        if not isinstance(child, dict):
            raise CaseError('Malformed study child.')
        name = child.get('path')
        if not isinstance(name, str) or not re.fullmatch(r'levels/moose-conduction-[A-Za-z0-9_.-]+', name) or name in seen:
            raise CaseError('Unsafe or duplicate study child.')
        seen.add(name)
        child_report = root/name/'run.json'
        if child_report.is_symlink() or any(p.is_symlink() for p in child_report.parents):
            raise CaseError('Linked child report.')
        child_bytes = _bytes(child_report, 128*1024)
        if hashlib.sha256(child_bytes).hexdigest() != child.get('run_sha256'):
            raise CaseError('Child report mismatch.')
        checked = inspect_moose_conduction(root/name)
        expected = study.case.model_copy(update={'elements': study.case.elements*2**i})
        if checked['report']['request_sha256'] != case_digest(expected):
            raise CaseError('Child mesh or physics mismatch.')
        fields.append(checked['result'])
    result = summarize(study, fields)
    if (not _same(result, json.loads(_bytes(root/'result.json', 128*1024)), absolute=1e-12)
            or report.get('status') != result['status']
            or report.get('convergence_qualified') is not result['convergence_qualified']):
        raise CaseError('Study results do not reproduce.')
    return dict(report=report, result=result)
