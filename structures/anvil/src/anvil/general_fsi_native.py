"""Owned Windows SU2/CalculiX participants for bounded 3D quasi-static FSI.

The planar preCICE adapter is unchanged. This serial backend uses the checked
interface_transfer map, restores reference inputs per trial, and replays native
pressure and structural files before accepting an equilibrium window.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import numpy as np
from .general_fsi import GeneralFSISettings, Budget, iterate, residuals
from .solids import SolidCase, FACES, SolidForce

BACKEND='windows_owned_serial_quasi_static'
SCOPE='experimental curved-interface integration; no transient or aircraft qualification'


def _write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False)+'\n', encoding='utf-8', newline='\n')


def _read(path):
    from whisper.captured_project_setup import _no_link_path
    p = Path(path)
    _no_link_path(p)
    if p.is_symlink() or not p.is_file() or p.stat().st_size > 32*1024**2:
        raise ValueError('Missing, linked or oversized general FSI evidence.')
    return p.read_bytes()


def _json(path):
    from whisper.legacy_capsule import _json as strict_json
    return strict_json(_read(path))
def _sha(raw): return hashlib.sha256(raw).hexdigest()


def _inventory(root, exclude=(), checkpoint=lambda:None):
    from .fsi_native import scan_budget
    scan_budget(root, 2048*1024**2, 20000)
    output={}
    for p in sorted(root.rglob('*')):
        checkpoint()
        if p.is_file() and p.relative_to(root).as_posix() not in exclude:
            output[p.relative_to(root).as_posix()]=_sha(_read(p))
    return output


def _verify_files(root, inventory, checkpoint=lambda:None):
    if not isinstance(inventory, dict) or not inventory or len(inventory)>20000:
        raise ValueError('Invalid general FSI inventory.')
    for name, digest in inventory.items():
        checkpoint()
        if (not isinstance(name, str) or '\\' in name or name.startswith('/') or
                any(v in ('', '.', '..') for v in name.split('/')) or ':' in name):
            raise ValueError('Unsafe general FSI evidence path.')
        p = root
        for part in name.split('/'):
            p = p/part
            if p.is_symlink(): raise ValueError('Linked general FSI evidence path.')
        if _sha(_read(p)) != digest: raise ValueError('General FSI evidence checksum mismatch: '+name)


def interfaces(case, packet, settings, options=None):
    from .interface_transfer import InterfaceSurface, build_interface_transfer, InterfaceTransferOptions
    nodes = case.mesh.region_nodes(settings.region)
    local = {n:i for i,n in enumerate(nodes)}
    triangles = []
    for element, face in case.mesh.face_regions[settings.region]:
        a,b,c,d,e,f = [local[case.mesh.tetrahedra[element][i]] for i in FACES[face-1]]
        triangles += [(a,d,f),(d,b,e),(f,e,c),(d,e,f)]
    structure = InterfaceSurface(node_ids=nodes, points_m=[case.mesh.nodes[i] for i in nodes],
        triangles=triangles, patch_name=settings.region)
    if (packet['units']!='SI' or packet['frame']!='+x aft, +y right, +z up' or
            packet['normal_convention']!='solid_outward'):
        raise ValueError('WHISPER interface requires SI body coordinates and solid-outward normals.')
    fluid = InterfaceSurface(node_ids=packet['global_point_ids'], points_m=packet['points_m'],
        triangles=packet['triangles'], patch_name=settings.region)
    transfer = build_interface_transfer(structure, fluid,
        None if options is None else InterfaceTransferOptions.model_validate(options))
    return nodes, transfer


def _configuration(root, case, recipe):
    if case is None:
        # Preserved configurations keep every option and comment byte-for-byte.
        from whisper.legacy_capsule import verify_capsule
        checked=verify_capsule(root/'cfd/source')
        if recipe is not None or checked.record['context']['confirmed_mesh_frame'] is not True:
            raise ValueError('Preserved capsules do not accept a replacement canonical recipe.')
        return
    from whisper.preparation import configuration
    text,_ = configuration(case, root/'cfd/source/inputs/mesh.su2', recipe)
    if text != _read(root/'cfd/source/inputs/case.cfg').decode():
        raise ValueError('Baseline WHISPER physics/numerics differ from the canonical requested flow recipe.')


def prepare_general_fsi(bundle, solid_case, recipe, settings, output, *, su2_cfd, su2_def,
                        calculix, transfer_options=None, checkpoint=lambda:None):
    from whisper.models import RunManifest, ConvergenceCriteria
    from whisper.preparation import ExternalFlowRecipe
    from .whisper_guard import inspect_pressure, export_pressure
    from .fsi_native import tetra_mesh
    checkpoint();s = GeneralFSISettings.model_validate(settings); case = SolidCase.model_validate(solid_case)
    if transfer_options is not None:
        from .interface_transfer import InterfaceTransferOptions
        transfer_options=InterfaceTransferOptions.model_validate(transfer_options).model_dump(mode='json')
    source = Path(bundle); packet = inspect_pressure(source,checkpoint=checkpoint)
    if packet.get('source_kind') == 'windows_capsule':
        if recipe is not None: raise ValueError('Use recipe=null to retain the exact WHISPER capsule configuration.')
        flow=None
    else:
        recipe=ExternalFlowRecipe.model_validate(recipe)
        flow=RunManifest.model_validate_json(_read(source/'source/manifest.json')).case
    tetra_mesh(_read(source/'source/inputs/mesh.su2'))
    nodes, transfer = interfaces(case, packet, s, transfer_options)
    checkpoint()
    binaries = dict(su2_cfd=str(su2_cfd), su2_def=str(su2_def), calculix=str(calculix))
    for name, value in binaries.items():
        if not Path(value).is_absolute() or not Path(value).is_file():
            raise ValueError('Select an absolute native executable for '+name)
    from whisper.captured_project_setup import _no_link_path
    root=Path(output).absolute()
    ancestor=root
    while not ancestor.exists() and not ancestor.is_symlink():ancestor=ancestor.parent
    _no_link_path(ancestor);checkpoint()
    root.mkdir(parents=True, exist_ok=False)
    export_pressure(source/'source', root/'cfd', marker=packet['marker'],
        reference_pressure_pa=packet['reference_pressure_pa'],
        criteria=ConvergenceCriteria.model_validate(packet['criteria']),
        allow_initially_converged=packet['allow_initially_converged'],checkpoint=checkpoint)
    if inspect_pressure(root/'cfd',checkpoint=checkpoint) != packet: raise ValueError('WHISPER source changed during capture.')
    _configuration(root, flow, recipe)
    for name, data in [('solid-case',case.model_dump(mode='json')), ('flow-case',None if flow is None else flow.model_dump(mode='json')),
                       ('recipe',None if recipe is None else recipe.model_dump(mode='json')), ('settings',s.model_dump(mode='json')),
                       ('executables',binaries), ('transfer-options',transfer_options),
                       ('interface',transfer.to_record())]:
        checkpoint();_write(root/(name+'.json'), data)
    _write(root/'preparation.json',dict(format='anvil-general-fsi-preparation', schema_version=1,
        files=_inventory(root,checkpoint=checkpoint), scope='experimental steady Euler pressure / linear C3D10 equilibrium'))
    checkpoint()
    return root


def verify_preparation(root, *, checkpoint=lambda:None):
    from whisper.models import AnalysisCase
    from whisper.preparation import ExternalFlowRecipe
    from .whisper_guard import inspect_pressure
    root = Path(root)
    if root.is_symlink() or not root.is_dir(): raise ValueError('Select a regular prepared FSI directory.')
    prep = _json(root/'preparation.json')
    if prep.get('format')!='anvil-general-fsi-preparation' or prep.get('schema_version')!=1:
        raise ValueError('Unsupported general FSI preparation.')
    _verify_files(root, prep['files'],checkpoint)
    s = GeneralFSISettings.model_validate(_json(root/'settings.json'))
    case = SolidCase.model_validate(_json(root/'solid-case.json'))
    flow = _json(root/'flow-case.json'); recipe = _json(root/'recipe.json')
    if flow is not None: flow=AnalysisCase.model_validate(flow)
    if recipe is not None: recipe=ExternalFlowRecipe.model_validate(recipe)
    checkpoint();packet = inspect_pressure(root/'cfd',checkpoint=checkpoint)
    if (packet.get('source_kind')=='windows_capsule')!=(flow is None):
        raise ValueError('General FSI source mode does not match the captured WHISPER evidence.')
    nodes, transfer = interfaces(case, packet, s, _json(root/'transfer-options.json'))
    if transfer.to_record()!=_json(root/'interface.json'): raise ValueError('Interface transfer does not replay.')
    _configuration(root, flow, recipe);checkpoint()
    return s, case, flow, recipe, packet, nodes, transfer


def deform_reference(reference, config, packet, displacement, output, executable, budget):
    from whisper.pressure_exchange import read_surface
    from whisper.standalone_windows import _wait, owner_api
    from .fsi_native import verify_deformation
    root = Path(output); root.mkdir()
    ids, x, _ = read_surface(reference, packet['marker'])
    target = x + np.asarray(displacement)
    if target.shape!=x.shape or not np.isfinite(target).all(): raise ValueError('Invalid absolute interface motion.')
    (root/'mesh.su2').write_bytes(reference)
    (root/'surface_positions.dat').write_text('\n'.join(str(i)+' '+' '.join(f'{v:.17g}' for v in p)
        for i,p in zip(ids,target))+'\n', encoding='ascii', newline='\n')
    text = motion_configuration(config,packet['marker'])
    (root/'case.cfg').write_text(text, encoding='ascii', newline='\n')
    binary = Path(executable); before = _sha(binary.read_bytes()); budget.check()
    _write(root/'runtime-pin.json',dict(executable_sha256=before,version='8.5.0'))
    owner = owner_api()(binary, before, root, root/'stdout.log', root/'stderr.log',
        timeout_seconds=budget.remaining_solver_time(), pre_resume=budget.check)
    facts = _wait(owner,budget); _write(root/'owner.json',facts); budget.check()
    if facts['status']!='completed' or not facts['executable_unchanged'] or _sha(binary.read_bytes())!=before:
        raise RuntimeError('Owned SU2_DEF did not complete with the pinned executable.')
    if not re.search(r'\b8\.5\.0\b',_read(root/'stdout.log').decode(errors='replace')):
        raise ValueError('SU2_DEF 8.5.0 required.')
    raw = _read(root/'deformed.su2')
    _write(root/'deformation.json',verify_deformation(reference,raw,packet['marker'],target))
    return raw


def motion_configuration(config, marker):
    from whisper.workbench.cfd_run import update_config
    return update_config(config, dict(DV_KIND='SURFACE_FILE', DV_MARKER=f"( {marker} )",
        DV_PARAM='( 1 )', DV_VALUE='1', DV_FILENAME='surface_positions.dat', MESH_OUT_FILENAME='deformed.su2',
        REORIENT_ELEMENTS='NO', DEFORM_LINEAR_SOLVER='FGMRES', DEFORM_LINEAR_SOLVER_ITER='1000',
        DEFORM_LINEAR_SOLVER_ERROR='1e-12', DEFORM_NONLINEAR_ITER='1', DEFORM_STIFFNESS_TYPE='INVERSE_VOLUME'))


def loaded_case(case, nodes, forces):
    data = case.model_dump(mode='json')
    data['forces'] += [SolidForce(node=n, force_n=tuple(f)).model_dump(mode='json')
                       for n,f in zip(nodes,forces) if np.any(f)]
    return SolidCase.model_validate(data)


def _pressure(directory, packet, *, checkpoint=lambda:None):
    from whisper.models import ConvergenceCriteria
    from .whisper_guard import pressure_from_run
    return pressure_from_run(directory,packet['marker'],packet['reference_pressure_pa'],
        ConvergenceCriteria.model_validate(packet['criteria']),
        allow_initially_converged=packet['allow_initially_converged'],checkpoint=checkpoint)


def _saved_capsule_trial(root, directory, mesh):
    """Preserve the WHISPER snapshot; change only mesh geometry, never settings."""
    from whisper.legacy_capsule import admit_capsule
    config=_read(root/'cfd/source/inputs/case.cfg')
    context=_json(root/'cfd/source/admission.json')['context']
    admission=admit_capsule(config,mesh,roles=context['roles'],confirmed_mesh_frame=True,
        mesh_reference='mesh.su2',execution_mode='serial',processes=1,threads=1)
    if admission.config!=config: raise ValueError('Preserved trial unexpectedly rewrote captured CFD settings.')
    directory.mkdir()
    (directory/'case.cfg').write_bytes(config);(directory/'mesh.su2').write_bytes(mesh)
    _write(directory/'case.json',dict(config_sha256=_sha(config),mesh=dict(sha256=_sha(mesh)),
        boundaries={role:[name for name,value in context['roles'].items() if value==role]
                    for role in ('wall','farfield','symmetry')}))
    return directory/'case.cfg'


def execute_fluid_trial(root, d, raw, flow, recipe, exes, budget):
    """Replay either the preserved capsule or the canonical WHISPER flow on the deformed mesh."""
    from whisper.preparation import prepare_3d
    from whisper.standalone_windows import execute_prepared
    if flow is None:
        from whisper.legacy_owned_run import execute_saved_case
        saved=_saved_capsule_trial(root,d/'saved',raw)
        execute_saved_case(saved,d/'cfd',executable=exes['su2_cfd'],confirmed_mesh_frame=True,
            timeout_seconds=budget.remaining_solver_time(),cancel=budget)
    else:
        (d/'mesh.su2').write_bytes(raw)
        current = flow.model_copy(deep=True); current.geometry.uri='mesh.su2'; current.geometry.sha256=_sha(raw)
        _write(d/'case.json',current.model_dump(mode='json'))
        prepared = prepare_3d(d/'case.json',recipe,d/'prepared')
        execute_prepared(prepared,d/'cfd',executable=exes['su2_cfd'],
                         timeout_seconds=budget.remaining_solver_time(),cancel=budget)


def run_general_fsi(directory, *, cancel_event=None):
    if os.name!='nt': raise RuntimeError('This native general FSI backend requires the Windows shared process owner. Linux preCICE remains a separate adapter.')
    from .fsi_participant import moving_pressure_forces
    from .calculix import solve_solid
    from .solid_archives import read_solid_run
    from whisper.captured_project_setup import _no_link_path
    root=Path(directory).absolute();_no_link_path(root)
    s,case,flow,recipe,packet,nodes,transfer = verify_preparation(root)
    exes = _json(root/'executables.json')
    if set(exes)!={'su2_cfd','su2_def','calculix'}: raise ValueError('Unexpected participant executable inventory.')
    pins = {k:_sha(Path(v).read_bytes()) for k,v in exes.items()}
    with (root/'run.lock').open('x') as stream: stream.write(str(os.getpid())+'\n')
    budget = Budget(s,root,cancel_event)
    reference = _read(root/'cfd/source/inputs/mesh.su2')
    config = _read(root/'cfd/source/inputs/case.cfg').decode()
    checkpoint = dict(reference_mesh_sha256=_sha(reference), solid_case_sha256=_sha(_read(root/'solid-case.json')),
                      displacement_m=np.zeros((len(nodes),3)).tolist(), committed=False)
    _write(root/'checkpoint.json',checkpoint); _write(root/'runtime-pins.json',pins)
    report = dict(format='anvil-general-fsi-run',schema_version=1,passed=False,status='running',
                  backend=BACKEND, scope=SCOPE)
    _write(root/'run.json',report)
    try:
        def restore():
            budget.check()
            if _sha(_read(root/'cfd/source/inputs/mesh.su2'))!=checkpoint['reference_mesh_sha256'] or _sha(_read(root/'solid-case.json'))!=checkpoint['solid_case_sha256']:
                raise ValueError('Immutable reference checkpoint changed.')
        def fluid(u,index):
            d = root/f'iteration-{index:04d}'; d.mkdir()
            motion = transfer.displacements(u)
            if np.linalg.norm(motion,axis=1).max()>s.max_displacement_fraction*float(np.ptp(np.asarray(case.mesh.nodes),axis=0).max()):
                raise ValueError('Mapped fluid wall motion exceeds the small-displacement limit.')
            raw = deform_reference(reference,config,packet,motion,d/'mesh-motion',exes['su2_def'],budget)
            execute_fluid_trial(root,d,raw,flow,recipe,exes,budget)
            budget.check(); pressure = _pressure(d/'cfd',packet,checkpoint=budget.check)
            _write(d/'pressure.json',pressure)
            force = moving_pressure_forces(pressure,packet)
            audit=transfer.audit(u,force)
            _write(d/'transfer-audit.json',audit)
            if audit.get('passed') is not True: raise ValueError('Interface force/moment/work checks failed.')
            return transfer.forces(force)
        def solid(f,index):
            d = root/f'iteration-{index:04d}'
            solved = solve_solid(loaded_case(case,nodes,f),d,executable=exes['calculix'],
                timeout_s=budget.remaining_solver_time(),cancel_event=budget)
            solved.rename(d/'solid'); budget.check()
            return np.asarray(read_solid_run(d/'solid',checkpoint=budget.check)['result']['displacement_m'])[nodes]
        final = iterate(s,initial=checkpoint['displacement_m'],
            length_m=float(np.ptp(np.asarray(case.mesh.nodes),axis=0).max()),fluid=fluid,solid=solid,
            restore=restore,record=lambda row:_write(root/f"iteration-{row['iteration']:04d}"/'exchange.json',row),
            checkpoint=budget.check)
        verify_preparation(root,checkpoint=budget.check); budget.check()
        if any(_sha(Path(exes[k]).read_bytes())!=v for k,v in pins.items()): raise ValueError('Native executable changed during coupling.')
        report.update(status='equilibrium_checks_passed',passed=True,iterations=final['iteration'],
                      rollbacks=final['iteration']-1,checks=final['checks'])
        # Replay while the public report still says running; only promote after native evidence agrees.
        _replay(root,report,checkpoint=budget.check);budget.check()
        _write(root/'committed.json',_commit(final))
        report['files'] = _inventory(root,('run.json',),budget.check)
        budget.check(force_evidence=True)
    except BaseException as exc:
        try:budget.check()
        except BaseException as stopped:exc=stopped
        report.update(passed=False,status='canceled' if isinstance(exc,InterruptedError) else 'failed',error=str(exc))
        raise exc
    finally:
        report['elapsed_seconds'] = __import__('time').monotonic()-budget.start
        _write(root/'run.json',report)
    return report


def _commit(final):
    return dict(iteration=final['iteration'],fluid_displacement_m=final['displacement_in_m'],
                solid_displacement_m=final['displacement_out_m'],force_n=final['force_n'],
                compatibility_error_m=final['checks']['displacement_error_m'])


def _replay(root, report, *, checkpoint=lambda:None):
    from whisper.models import RunManifest
    from whisper.preparation import configuration
    from .fsi_native import verify_deformation
    from .fsi_participant import moving_pressure_forces
    from .solid_archives import read_solid_run
    s,case,flow,recipe,packet,nodes,transfer = verify_preparation(root,checkpoint=checkpoint)
    from .fsi_native import scan_budget
    scan_budget(root,s.output_limit_mib*1024**2,20000)
    n = report.get('iterations')
    if type(n) is not int or not 2<=n<=s.max_iterations: raise ValueError('Invalid converged iteration count.')
    if {p.name for p in root.glob('iteration-*')}!={f'iteration-{i:04d}' for i in range(1,n+1)}:
        raise ValueError('Native trial inventory differs from the accepted iteration count.')
    previous = None; u = np.zeros((len(nodes),3)); expected_checks = None
    reference = _read(root/'cfd/source/inputs/mesh.su2')
    pins=_json(root/'runtime-pins.json')
    if set(pins)!={'su2_cfd','su2_def','calculix'} or any(not re.fullmatch('[a-f0-9]{64}',v) for v in pins.values()):
        raise ValueError('Invalid native runtime pins.')
    reference_checkpoint=dict(reference_mesh_sha256=_sha(reference),solid_case_sha256=_sha(_read(root/'solid-case.json')),
                    displacement_m=u.tolist(),committed=False)
    if _json(root/'checkpoint.json')!=reference_checkpoint:raise ValueError('Immutable reference checkpoint does not replay.')
    limit = s.max_displacement_fraction*float(np.ptp(np.asarray(case.mesh.nodes),axis=0).max())
    for index in range(1,n+1):
        checkpoint()
        d = root/f'iteration-{index:04d}'; row = _json(d/'exchange.json')
        if row.get('iteration')!=index or row.get('restored_reference') is not True or not np.array_equal(u,row['displacement_in_m']):
            raise ValueError('Coupling checkpoint/relaxation history does not replay.')
        force = np.asarray(row['force_n']); v = np.asarray(row['displacement_out_m'])
        checks = residuals(u,v,force,previous,s)
        if (checks!=row['checks'] or checks['passed']!=(index==n) or row.get('accepted')!=(index==n)
                or max(np.linalg.norm(u,axis=1).max(),np.linalg.norm(v,axis=1).max())>limit):
            raise ValueError('Stored coupling convergence or small-displacement evidence does not replay.')
        # Replay every native trial, including rejected work; a forged relaxation history cannot be accepted.
        pressure = _pressure(d/'cfd',packet,checkpoint=checkpoint)
        if pressure!=_json(d/'pressure.json'): raise ValueError('Native pressure packet changed.')
        mesh = _read(d/'cfd/inputs/mesh.su2')
        motion=transfer.displacements(u)
        if np.linalg.norm(motion,axis=1).max()>limit:raise ValueError('Mapped fluid wall exceeds the retained displacement limit.')
        _replay_motion(root,d,packet,reference,mesh,motion,pins['su2_def'])
        if flow is None:
            if _read(d/'cfd/inputs/case.cfg')!=_read(root/'cfd/source/inputs/case.cfg'):
                raise ValueError('Preserved WHISPER CFD settings changed between trials.')
            base=_json(root/'cfd/source/admission.json')['context']
            native=_json(d/'cfd/admission.json')['context']
            if native!=dict(base,mesh_reference='mesh.su2',threads=1):
                raise ValueError('Preserved WHISPER roles/frame/execution profile changed.')
            runtime=_json(d/'cfd/runtime.json')
            if runtime.get('executable_sha256')!=pins['su2_cfd']: raise ValueError('Preserved CFD runtime pin changed.')
        else:
            native = RunManifest.model_validate_json(_read(d/'cfd/manifest.json'))
            expected = flow.model_copy(deep=True); expected.geometry.uri='native/mesh.su2'; expected.geometry.sha256=_sha(mesh)
            if native.case!=expected: raise ValueError('Native CFD physics changed between trials.')
            text,_ = configuration(expected,d/'cfd/inputs/mesh.su2',recipe)
            if text!=_read(d/'cfd/inputs/case.cfg').decode(): raise ValueError('Native CFD recipe changed.')
            if _json(d/'cfd/execution.json')['executable_sha256']!=pins['su2_cfd']:raise ValueError('Canonical CFD runtime pin changed.')
        verify_deformation(reference,mesh,packet['marker'],np.asarray(packet['points_m'])+transfer.displacements(u))
        f = moving_pressure_forces(pressure,packet)
        if not np.allclose(transfer.forces(f),force,rtol=1e-12,atol=1e-12): raise ValueError('Native force does not replay.')
        audit=transfer.audit(u,f)
        if audit.get('passed') is not True or audit!=_json(d/'transfer-audit.json'): raise ValueError('Interface transfer audit failed or changed.')
        structural = read_solid_run(d/'solid',checkpoint=checkpoint)
        if _json(d/'solid/run.json')['executable_sha256']!=pins['calculix']: raise ValueError('Structural runtime pin changed.')
        if structural['case']!=loaded_case(case,nodes,force): raise ValueError('Native structural load case changed.')
        if not np.allclose(np.asarray(structural['result']['displacement_m'])[nodes],v,rtol=1e-12,atol=1e-14):
            raise ValueError('Native structural displacement does not replay.')
        previous=force; u=u+s.relaxation*(v-u); expected_checks=checks
    if report.get('checks')!=expected_checks or report.get('rollbacks')!=n-1:
        raise ValueError('General FSI result summary does not replay.')


def _replay_motion(root,d,packet,reference,mesh,motion,pin):
    from whisper.owned_su2 import validate_termination
    from whisper.pressure_exchange import read_surface
    from .fsi_native import verify_deformation
    directory=d/'mesh-motion'
    facts=validate_termination(_json(directory/'owner.json'))
    if (facts['status']!='completed' or not facts['cleanup_verified'] or not facts['root_exited'] or
            not facts['executable_unchanged'] or facts['output_budget_exceeded']):
        raise ValueError('SU2_DEF owned completion did not replay.')
    if _json(directory/'runtime-pin.json')!=dict(executable_sha256=pin,version='8.5.0'):
        raise ValueError('SU2_DEF runtime pin changed.')
    if not re.search(r'\b8\.5\.0\b',_read(directory/'stdout.log').decode(errors='replace')):
        raise ValueError('SU2_DEF version evidence missing.')
    if _read(directory/'mesh.su2')!=reference or _read(directory/'deformed.su2')!=mesh:
        raise ValueError('SU2_DEF reference/output mesh changed.')
    config=motion_configuration(_read(root/'cfd/source/inputs/case.cfg').decode(),packet['marker'])
    if _read(directory/'case.cfg').decode()!=config:raise ValueError('SU2_DEF configuration changed.')
    ids,x,_=read_surface(reference,packet['marker']);target=x+motion
    positions='\n'.join(str(i)+' '+' '.join(f'{v:.17g}' for v in p) for i,p in zip(ids,target))+'\n'
    if _read(directory/'surface_positions.dat').decode()!=positions:raise ValueError('SU2_DEF absolute target checkpoint changed.')
    if verify_deformation(reference,mesh,packet['marker'],target)!=_json(directory/'deformation.json'):
        raise ValueError('SU2_DEF deformation checks do not replay.')


def read_general_fsi_run(directory, *, checkpoint=lambda:None):
    root=Path(directory); report=_json(root/'run.json')
    if (report.get('format')!='anvil-general-fsi-run' or report.get('schema_version')!=1 or
            report.get('status')!='equilibrium_checks_passed' or report.get('passed') is not True or 'error' in report or
            report.get('backend')!=BACKEND or report.get('scope')!=SCOPE):
        raise ValueError('Only a completed native equilibrium can be reopened.')
    _verify_files(root,report.get('files'),checkpoint)
    if _inventory(root,('run.json',),checkpoint)!=report['files']: raise ValueError('General FSI archive inventory changed.')
    _replay(root,report,checkpoint=checkpoint)
    final=_json(root/f"iteration-{report['iterations']:04d}"/'exchange.json')
    if _json(root/'committed.json')!=_commit(final):
        raise ValueError('Committed interface does not match the accepted native trial.')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    prepare=commands.add_parser('prepare'); prepare.add_argument('request',type=Path); prepare.add_argument('output',type=Path)
    for verb in ('run','inspect'):
        command=commands.add_parser(verb); command.add_argument('directory',type=Path)
    args=parser.parse_args()
    if args.command=='run': result=run_general_fsi(args.directory)
    elif args.command=='inspect': result=read_general_fsi_run(args.directory)
    else:
        r=_json(args.request)
        result=str(prepare_general_fsi(r['pressure_bundle'],_json(r['solid_case']),None if r.get('recipe') is None else _json(r['recipe']),
            r['settings'],args.output,transfer_options=r.get('transfer_options'),**r['executables']))
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
