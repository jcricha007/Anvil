"""Bounded MOOSE 1D constant-coefficient steady conduction, with replay audit."""
import csv
import io
import json
import math
import os
import re
from pathlib import Path, PurePosixPath
import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from .models import CaseError
from .io import case_digest
from .engineering_runs import new_run, seal_run
from .coupling import _paired
from .beam_archives import _bytes, _same
from .mystran_native import _hash, MAX_FILE_BYTES, MAX_WORK_BYTES, NativeCheckError

VERSION = "snapshot-20-10-27-58039-ged2a20bfc7"
TOLERANCE = 1e-8


class MooseConduction(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    length_m: float = Field(default=1, ge=1e-6, le=1e6)
    area_m2: float = Field(default=1, ge=1e-12, le=1e12)
    conductivity_w_mk: float = Field(default=10, ge=1e-6, le=1e6)
    heat_source_w_m3: float = Field(default=100, ge=0, le=1e9)
    left_temperature_k: float = Field(default=300, ge=0, le=1e6)
    right_temperature_k: float = Field(default=400, ge=0, le=1e6)
    elements: int = Field(default=20, ge=2, le=1000, strict=True)


def validated_case(request):
    c = MooseConduction.model_validate(request)
    peak = max(c.left_temperature_k, c.right_temperature_k) + c.heat_source_w_m3 * c.length_m**2 / (8*c.conductivity_w_mk)
    if peak > 1e7:
        raise CaseError("Temperature scale exceeds the qualified conduction range.")
    return c


def render_deck(request):
    c = validated_case(request)
    return f"""[Mesh]
  type = GeneratedMesh
  dim = 1
  nx = {c.elements}
  xmin = 0
  xmax = {c.length_m:.17g}
[]
[Variables]
  [temperature]
    family = LAGRANGE
    order = FIRST
  []
[]
[Kernels]
  [conduction]
    type = Diffusion
    variable = temperature
  []
  [source]
    type = BodyForce
    variable = temperature
    value = {c.heat_source_w_m3 / c.conductivity_w_mk:.17g}
  []
[]
[BCs]
  [left]
    type = DirichletBC
    variable = temperature
    boundary = left
    value = {c.left_temperature_k:.17g}
  []
  [right]
    type = DirichletBC
    variable = temperature
    boundary = right
    value = {c.right_temperature_k:.17g}
  []
[]
[VectorPostprocessors]
  [field]
    type = LineValueSampler
    variable = temperature
    start_point = '0 0 0'
    end_point = '{c.length_m:.17g} 0 0'
    num_points = {c.elements + 1}
    sort_by = x
    execute_on = FINAL
  []
[]
[Executioner]
  type = Steady
  solve_type = NEWTON
  nl_abs_tol = 1e-12
  nl_rel_tol = 1e-12
  petsc_options_iname = '-pc_type'
  petsc_options_value = 'lu'
[]
[Outputs]
  file_base = solution
  csv = true
  execute_on = FINAL
[]
"""


def audit_field(request, csv_text):
    c = validated_case(request)
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    if len(rows) != c.elements + 1:
        raise CaseError("MOOSE field has the wrong sample count.")
    try:
        x = np.array([float(r['x']) for r in rows])
        t = np.array([float(r['temperature']) for r in rows])
    except (KeyError, ValueError, TypeError) as exc:
        raise CaseError("Malformed MOOSE CSV field.") from exc
    expected_x = np.linspace(0, c.length_m, c.elements+1)
    if not np.isfinite(x).all() or not np.isfinite(t).all() or np.any(t < 0) or not np.allclose(x, expected_x, rtol=1e-10, atol=c.length_m*1e-12):
        raise CaseError("Invalid MOOSE coordinates or temperatures.")
    h = c.length_m/c.elements
    k = c.conductivity_w_mk*c.area_m2/h
    load = c.heat_source_w_m3*c.area_m2*h
    residual = k*(2*t[1:-1]-t[:-2]-t[2:])-load
    scale = k*(2*np.abs(t[1:-1])+np.abs(t[:-2])+np.abs(t[2:]))+abs(load)
    relative = np.divide(np.abs(residual), scale, out=np.zeros_like(scale), where=scale != 0)
    left = k*(t[0]-t[1])-load/2
    right = k*(t[-1]-t[-2])-load/2
    generation = c.heat_source_w_m3*c.area_m2*c.length_m
    exact = c.left_temperature_k+(c.right_temperature_k-c.left_temperature_k)*x/c.length_m + c.heat_source_w_m3*x*(c.length_m-x)/(2*c.conductivity_w_mk)
    checks = {
        'free_equilibrium_relative': float(max(relative)),
        'analytical_nodal_relative': float(max(abs(t-exact)) / max(1, max(abs(exact)))),
        'boundary_temperature_relative': float(max(abs(t[0]-c.left_temperature_k), abs(t[-1]-c.right_temperature_k))/max(1,c.left_temperature_k,c.right_temperature_k)),
        'heat_balance_relative': float(abs(left+right+generation)/max(abs(left)+abs(right)+generation, np.finfo(float).tiny)),
    }
    return {'kind':'moose_conduction_result','request_sha256':case_digest(c), 'passed':all(v<=TOLERANCE for v in checks.values()),'checks':checks,
            'x_m':x.tolist(),'temperature_k':t.tolist(),'element_heat_flux_w_m2':(-c.conductivity_w_mk*np.diff(t)/h).tolist(),
            'boundary_heat_input_w':[float(left),float(right)],'generated_heat_w':generation,
            'scope':'steady_1d_constant_conduction_single_rank',
            'warnings':['No transient, nonlinear, multidimensional or mechanical physics.', 'Nodal exactness for this constant-source problem does not establish general mesh convergence.']}


def completed_log(text):
    return ('Solve Converged!' in text
            and re.search(r'Num Processors:\s+1\b',text) is not None
            and re.search(r'Num Threads:\s+1\b',text) is not None
            and 'MOOSE Version:           git commit ed2a20bfc7' in text)


def solve_moose_conduction(request, output='runs', *, executable=None, timeout_s=120):
    c = validated_case(request)
    if not math.isfinite(timeout_s) or not 1<=timeout_s<=600:
        raise CaseError('Timeout must be 1..600 seconds.')
    selected = executable or os.environ.get('ANVIL_MOOSE_EXECUTABLE')
    if not selected:
        raise CaseError('Set --executable or ANVIL_MOOSE_EXECUTABLE to the installed moose-opt.')
    binary = Path(selected).expanduser().resolve()
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise CaseError('MOOSE executable is unavailable.')
    folder = new_run(c, output, 'moose-conduction')
    (folder/'model.i').write_text(render_deck(c), encoding='utf-8')
    report = {'kind':'moose_conduction_run','passed':False,'status':'failed','request_sha256':case_digest(c),'backend_version':VERSION,
              'native_solver_executed':False,'native_solver_completed':False,'executable_sha256':_hash(binary)}
    try:
        _paired([('version',[str(binary),'--version'])], folder, min(timeout_s,15))
        if (folder/'version.stdout.log').read_text().strip() != 'Application Version: '+VERSION:
            raise CaseError('MOOSE executable version is not qualified.')
        _paired([('solve',[str(binary),'-i','model.i','--n-threads=1'])],folder,timeout_s,
                on_start=lambda name:report.update(native_solver_executed=True))
        if not completed_log((folder/'solve.stdout.log').read_text()):
            raise CaseError('Missing MOOSE convergence evidence.')
        report['native_solver_completed']=True
        fields = list(folder.glob('solution_field_*.csv'))
        if len(fields)!=1:
            raise CaseError('Expected exactly one MOOSE field CSV.')
        report['field_file']=fields[0].name
        result = audit_field(c, fields[0].read_text())
        (folder/'result.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
        report.update(passed=result['passed'], checks=result['checks'],status='checks_passed' if result['passed'] else 'checks_failed')
        if not result['passed']:
            raise CaseError('MOOSE conduction checks failed.')
        return folder,report
    except Exception as exc:
        report['error']=str(exc)
        raise NativeCheckError(str(exc),folder) from exc
    finally:
        seal_run(folder,report)


def inspect_moose_conduction(directory):
    root=Path(directory)
    if root.is_symlink():
        raise CaseError('Linked MOOSE archive.')
    report=json.loads(_bytes(root/'run.json',128*1024))
    if (report.get('kind')!='moose_conduction_run' or report.get('passed') is not True or report.get('status')!='checks_passed'
        or report.get('native_solver_executed') is not True or report.get('native_solver_completed') is not True
        or report.get('backend_version')!=VERSION or report.get('oversize_artifacts')!=[]):
        raise CaseError('Select a passing MOOSE archive.')
    field=report.get('field_file','')
    if not isinstance(field,str) or not re.fullmatch(r'solution_field_[0-9]+\.csv',field):
        raise CaseError('Unsafe MOOSE field filename.')
    files=report.get('files',{})
    required={'request.json','model.i','version.stdout.log','solve.stdout.log','result.json',field}
    if not isinstance(files,dict) or not required<=files.keys() or len(files)>32:
        raise CaseError('Incomplete MOOSE archive.')
    total=0
    for name,digest in files.items():
        if (not isinstance(name,str) or not name or PurePosixPath(name).is_absolute() or '\\' in name
            or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', part) for part in name.split('/'))):
            raise CaseError('Unsafe MOOSE artifact path.')
        if any(part.is_symlink() for part in [root/name, *(root/name).parents] if part != root.parent):
            raise CaseError('Linked MOOSE artifact.')
        data=_bytes(root/name,MAX_FILE_BYTES)
        total+=len(data)
        if total>MAX_WORK_BYTES or _hash(root/name)!=digest:
            raise CaseError('MOOSE checksum/size mismatch.')
    c=validated_case(json.loads((root/'request.json').read_text()))
    if case_digest(c)!=report.get('request_sha256') or (root/'model.i').read_text()!=render_deck(c):
        raise CaseError('MOOSE request/deck mismatch.')
    if (root/'version.stdout.log').read_text().strip()!='Application Version: '+VERSION or not completed_log((root/'solve.stdout.log').read_text()):
        raise CaseError('Missing MOOSE completion evidence.')
    result=audit_field(c,(root/field).read_text())
    if not result['passed'] or not _same(result,json.loads((root/'result.json').read_text()),absolute=1e-10) or not _same(result['checks'],report.get('checks'),absolute=1e-10):
        raise CaseError('MOOSE archive results do not reproduce.')
    return {'report':report,'result':result}
