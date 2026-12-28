"""Experimental MYSTRAN CBAR benchmark bridge, separate from membrane results."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from uuid import uuid4

import numpy as np

from .beams import beam_reference, validated_beam
from .io import case_digest, write_json_record
from .models import CaseError, SolveError
from .mystran import _real
from . import mystran_native as native

BEAM_TOLERANCE = 1e-5


def render_beam_deck(request, *, include_elements=False):
    b = validated_beam(request)
    basis = b.basis()
    lines = ['$ ANVIL experimental CBAR cantilever benchmark; SI m, N, Pa, rad',
             '$ local x: beam axis; local y: in-plane normal; PBAR I1 = integral y^2 dA',
             '$ uz, rx, ry suppressed; no torsion or 3D beam capability is claimed',
             '$ beam_sha256='+case_digest(b), 'SOL 1', 'CEND', 'TITLE = ANVIL CBAR benchmark',
             'ECHO = NONE', 'DISP(PRINT) = ALL', 'SPCFORCE(PRINT) = ALL', 'SPC = 1',
             'SUBCASE 1', '  LOAD = 2', 'BEGIN BULK']
    if include_elements:
        lines.insert(lines.index('SPC = 1'), 'ELFORCE(PRINT,ENGR) = ALL')
        lines.insert(lines.index('SPC = 1'), 'STRESS(PRINT) = ALL')
    serial = 0
    def card(name, *fields):
        # Generic large-field logical cards, four 16-column fields per line.
        nonlocal serial
        values = [str(v) for v in fields]
        if any(len(v) > 16 for v in values):
            raise CaseError('Beam deck field exceeds 16 columns.')
        count = max(2, (len(values)+3)//4)
        values += ['']*(4*count-len(values))
        labels = []
        for _ in range(count-1):
            serial += 1
            labels.append(f'*{serial:07d}')
        for i in range(count):
            prefix = name+'*' if i == 0 else labels[i-1]
            suffix = labels[i] if i < count-1 else ''
            lines.append(f'{prefix:<8}'+''.join(f'{v:>16}' for v in values[4*i:4*i+4])+f'{suffix:<8}')
    nodes = b.nodes_m()
    for i, (x, y) in enumerate(nodes, 1):
        card('GRID', i, 0, _real(x), _real(y), '0.', 0)
    for i in range(b.elements):
        card('CBAR', i+1, 1, i+1, i+2, _real(basis[1, 0]), _real(basis[1, 1]), '0.')
    # First row: PID MID A I1 I2 J NSM blank; second: eight recovery coords;
    # third: K1 K2 I12. J=0 is explicit because all torsion DOFs are suppressed.
    card('PBAR', 1, 1, _real(b.section.area_m2), _real(b.section.bending_inertia_m4),
         _real(b.section.out_of_plane_inertia_m4), '0.', '0.', '',
         *([_real(v) for v in [b.section.height_m/2,b.section.width_m/2,b.section.height_m/2,-b.section.width_m/2,-b.section.height_m/2,-b.section.width_m/2,-b.section.height_m/2,b.section.width_m/2]] if include_elements else ['']*8), _real(b.shear_factor), _real(b.shear_factor), '0.')
    card('MAT1', 1, _real(b.young_modulus_pa), '', _real(b.poisson_ratio))
    for i in range(b.elements+1):
        card('SPC', 1, i+1, '123456' if i == 0 else '345', '0.')
    global_force = np.array([b.axial_force_n, b.transverse_force_n])@basis
    for axis, value in enumerate(global_force):
        if value:
            direction = ['0.', '0.', '0.']; direction[axis] = '1.'
            card('FORCE', 2, b.elements+1, 0, _real(value), *direction)
    if b.end_moment_nm:
        card('MOMENT', 2, b.elements+1, 0, _real(b.end_moment_nm), '0.', '0.', '1.')
    lines.append('ENDDATA')
    return '\n'.join(lines)+'\n'


def export_beam(request, root='runs', *, include_elements=False):
    b = validated_beam(request)
    deck = render_beam_deck(b, include_elements=include_elements)
    folder = (Path(root)/f'beam-export-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")}-{uuid4().hex[:8]}').resolve()
    folder.mkdir(parents=True, exist_ok=False)
    write_json_record(b, folder/'beam.json')
    (folder/'model.bdf').write_bytes(deck.encode('ascii'))
    (folder/'reference.json').write_text(json.dumps(beam_reference(b), indent=2, allow_nan=False)+'\n', encoding='utf-8')
    from . import __version__
    manifest = {'schema_version': '1.0', 'kind': 'mystran_beam_export', 'application_version': __version__,
                'beam_sha256': case_digest(b), 'native_solver_executed': False, 'status': 'export_only',
                'files': {p.name: native._hash(p) for p in sorted(folder.iterdir())}}
    (folder/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    return folder


def compare_beam_nodal(request, data, *, rounding_diagnostics=None):
    """Compare every native nodal DOF/reaction plus force/moment balance and work."""
    b = validated_beam(request)
    reference = beam_reference(b)
    u, r = (np.asarray(data[k], dtype=float) for k in ('displacement_6dof', 'spc_force_6dof'))
    if u.shape != (b.elements+1, 6) or r.shape != u.shape or not np.isfinite(u).all() or not np.isfinite(r).all():
        raise SolveError('Beam nodal arrays must be finite, complete six-DOF records.')
    expected_u, expected_r = (np.asarray(reference[k]) for k in ('displacement_6dof', 'spc_force_6dof'))
    local_u, expected_local = u[:, :2]@b.basis().T, expected_u[:, :2]@b.basis().T
    displacement_scale = max(float(np.max(np.abs(expected_local))), 1e-30)
    rotation_scale = max(float(np.max(np.abs(expected_u[:, 5]))), displacement_scale/b.length_m)
    force_scale = max(abs(b.axial_force_n), abs(b.transverse_force_n), abs(b.end_moment_nm)/b.length_m, 1e-30)
    moment_scale = force_scale*b.length_m
    def relative_error(actual, expected, scale):
        return float(np.max(np.abs(actual-expected)))/scale
    # ES14.6 nodal print rounding propagates through the XY -> beam rotation.
    # Gate excess beyond that bound, retaining raw errors for inspection.
    absolute_u = np.abs(u[:, :2])
    bound = np.zeros_like(absolute_u)
    nonzero = absolute_u > 0
    bound[nonzero] = .5*10.**(np.floor(np.log10(absolute_u[nonzero]))-6)
    local_bound = bound@np.abs(b.basis().T)
    local_bound += 64*np.finfo(float).eps*(np.abs(u[:, :2])@np.abs(b.basis().T)+np.abs(expected_local))
    raw = {}
    checks = {}
    for i, name in enumerate(('axial', 'transverse')):
        scale = max(float(np.max(np.abs(expected_local[:, i]))), displacement_scale*1e-8)
        error = np.abs(local_u[:, i]-expected_local[:, i])
        raw[name+'_displacement_relative'] = float(np.max(error))/scale
        checks[name+'_displacement_excess_relative'] = float(np.max(np.maximum(error-local_bound[:, i], 0)))/scale
    if rounding_diagnostics is not None:
        rounding_diagnostics.update(raw, nodal_format='ES14.6',
                                    acceptance='local displacement excess beyond propagated print rounding')
    checks['rotation_relative'] = relative_error(u[:, 5], expected_u[:, 5], rotation_scale)
    checks['reaction_force_relative'] = relative_error(r[:, :3], expected_r[:, :3], force_scale)
    checks['reaction_moment_relative'] = relative_error(r[:, 3:], expected_r[:, 3:], moment_scale)
    checks['fixed_translation_relative'] = float(np.max(np.abs(u[0, :3])))/displacement_scale
    checks['fixed_rotation_relative'] = float(np.max(np.abs(u[0, 3:])))/rotation_scale
    checks['out_of_plane_translation_relative'] = float(np.max(np.abs(u[:, 2])))/displacement_scale
    checks['out_of_plane_rotation_relative'] = float(np.max(np.abs(u[:, 3:5])))/rotation_scale
    force = np.array([b.axial_force_n, b.transverse_force_n])@b.basis()
    checks['force_balance_relative'] = float(np.linalg.norm(r[:, :2].sum(axis=0)+force))/force_scale
    xy = b.nodes_m()
    total_moment = float(np.sum(xy[:, 0]*r[:, 1]-xy[:, 1]*r[:, 0]+r[:, 5]))
    total_moment += float(xy[-1, 0]*force[1]-xy[-1, 1]*force[0])+b.end_moment_nm
    checks['moment_balance_relative'] = abs(total_moment)/moment_scale
    work = float((force@u[-1, :2]+b.end_moment_nm*u[-1, 5])/2)
    checks['external_work_relative'] = abs(work/reference['strain_energy_j']-1)
    return checks, work


def check_mystran_beam(request, root='runs', *, executable=None, timeout_s=120, include_elements=False):
    b = validated_beam(request)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError('MYSTRAN timeout must be finite, positive and at most 3600 seconds.')
    binary = native._executable(executable)
    folder = export_beam(b, root, include_elements=include_elements)
    work = folder/'native'; work.mkdir()
    (work/'model.bdf').write_bytes((folder/'model.bdf').read_bytes())
    from . import __version__
    report = {'schema_version': '1.0', 'application_version': __version__, 'kind': 'mystran_beam_check', 'beam_sha256': case_digest(b),
              'status': 'failed', 'passed': False, 'native_solver_attempted': False,
              'native_solver_executed': False, 'native_solver_completed': False,
              'supported_version': native.SUPPORTED_VERSION, 'executable': str(binary),
              'executable_sha256': native._hash(binary),
              'official_windows_release_match': native._hash(binary) == native.WINDOWS_RELEASE_SHA256, 'tolerance_relative': BEAM_TOLERANCE,
              'timeout_s': timeout_s, 'scope': 'straight_cantilever_nodal_bending_benchmark',
              'warnings': ['Experimental nodal benchmark; element force/stress recovery is not certified.'], 'files': {}}
    try:
        native._execute([str(binary), '--version'], work, min(timeout_s, 10), 'version')
        version = re.search(r'\bMYSTRAN\s+Version\s+(\d+\.\d+\.\d+)\b', native._text(work/'version.stdout.log'), re.IGNORECASE)
        if not version or version[1] != native.SUPPORTED_VERSION:
            raise SolveError('Beam reader requires MYSTRAN '+native.SUPPORTED_VERSION+'.')
        report['native_version'] = version[1]
        report['native_solver_attempted'] = True
        native._execute([str(binary), 'model.bdf'], work, timeout_s, 'solve',
                        on_start=lambda: report.update(native_solver_executed=True))
        report['native_process_exit_code'] = 0
        f06_path = native._output(work, 'model.f06')
        text = native._text(f06_path)+native._text(work/'solve.stdout.log')+native._text(work/'solve.stderr.log')
        err_paths = [p for p in work.iterdir() if p.name.lower() == 'model.err']
        if len(err_paths) > 1:
            raise SolveError('Ambiguous MYSTRAN ERR output.')
        if err_paths:
            text += native._text(err_paths[0])
        if re.search(r'\*ERROR\b|PROCESSING TERMINATED|\b[1-9]\d*\s+FATAL MESSAGE', text, re.IGNORECASE):
            raise SolveError('MYSTRAN reported fatal beam diagnostics.')
        if native._hash(binary) != report['executable_sha256']:
            raise SolveError('MYSTRAN executable changed during beam check.')
        data = native.read_nodal_f06(f06_path, b.elements+1)
        report['native_solver_completed'] = True
        report['native_warning_lines'] = [line.strip() for line in text.splitlines() if '*WARNING' in line][:100]
        rounding = {}
        checks, work_energy = compare_beam_nodal(b, data, rounding_diagnostics=rounding)
        report["rounding_diagnostics"] = rounding
        report.update(checks=checks, external_work_energy_j=work_energy,
                      passed=all(math.isfinite(v) and v <= BEAM_TOLERANCE for v in checks.values()))
        if include_elements:
            from .beam_elements import parse_beam_elements, recover_beam_elements, ELEMENT_TOLERANCE
            fields = parse_beam_elements(native._text(f06_path), b.elements)
            recovered, element_checks = recover_beam_elements(b, fields)
            report['warnings'] = ['Linear planar beam section recovery; torsional stress and buckling are outside scope.']
            report['element_checks'] = element_checks
            report['element_tolerance_relative'] = ELEMENT_TOLERANCE
            report['passed'] = report['passed'] and all(math.isfinite(v) and v <= ELEMENT_TOLERANCE for v in element_checks.values())
            (folder/'native-elements.json').write_text(json.dumps(recovered, indent=2, allow_nan=False)+'\n', encoding='utf-8')
        report['status'] = 'beam_check_passed' if report['passed'] else 'comparison_failed'
        (folder/'native-nodal.json').write_text(json.dumps(data, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    except (OSError, ValueError, SolveError) as exc:
        report['error'] = str(exc)
        raise native.NativeCheckError(str(exc), folder) from exc
    finally:
        artifacts = [p for p in sorted(folder.rglob('*')) if p.is_file() and not p.is_symlink()]
        report['files'] = {p.relative_to(folder).as_posix(): native._hash(p) for p in artifacts if p.stat().st_size <= native.MAX_FILE_BYTES}
        report['oversize_artifacts'] = [p.relative_to(folder).as_posix() for p in artifacts if p.stat().st_size > native.MAX_FILE_BYTES]
        (folder/'beam-check.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    return native.NativeCheck(folder, report)
