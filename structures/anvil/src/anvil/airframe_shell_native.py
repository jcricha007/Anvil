"""Curved and joined S8 assemblies with independent native evidence replay."""
import json
import math
import re
from pathlib import Path, PurePosixPath
import numpy as np

from .airframe_shell_models import AirframeShellCase, airframe_shell_loads, expanded_geometry, element_patches
from .shell_models import G, W
from .models import SolveError, CaseError
from .calculix import calculix_executable, CCX_VERSION
from .mystran_native import _execute, _hash, _text, NativeCheckError, MAX_FILE_BYTES, MAX_WORK_BYTES
from .native_workspace import native_workspace
from .engineering_runs import new_run, seal_run
from .io import case_digest
from .beam_archives import _bytes, _json, _same

from .shell_native import TOLERANCE, shape20, _frd, read_shell_native, _rounding
from .airframe_shell_joint_checks import joint_checks


def _regular_ancestry(path):
    """Inspect the raw absolute path before resolution can hide junctions."""
    path=Path(path).absolute()
    for member in (path,*path.parents):
        try: metadata=member.lstat()
        except OSError as exc: raise CaseError('Missing or unreadable airframe shell evidence.') from exc
        if member.is_symlink() or getattr(metadata,'st_file_attributes',0)&0x400:
            raise CaseError('Linked or reparse airframe shell evidence is unsupported.')


def render_airframe_shell_deck(case):
    case = AirframeShellCase.model_validate(case.model_dump(mode='json') if isinstance(case,AirframeShellCase) else case)
    lines = ['*HEADING', 'ANVIL curved joined S8 shell - SI m N Pa', '*NODE,NSET=ALLN']
    lines += [f'{i+1}, '+', '.join(f'{v:.12e}' for v in xyz) for i,xyz in enumerate(case.nodes)]
    lines += ['*ELEMENT,TYPE=S8,ELSET=ALLE']
    lines += [f'{i+1}, '+', '.join(str(j+1) for j in row) for i,row in enumerate(case.quads)]
    for i,patch in enumerate(case.patches):
        lines += [f'*ELSET,ELSET=P{i}']
        lines += [','.join(str(e+1) for e in patch.elements[j:j+16]) for j in range(0,len(patch.elements),16)]
        lines += [f'*MATERIAL,NAME=M{i}', '*ELASTIC',
                  f'{patch.material.young_modulus_pa:.12e}, {patch.material.poisson_ratio:.12e}',
                  f'*SHELL SECTION,ELSET=P{i},MATERIAL=M{i}', f'{patch.thickness_m:.12e}']
    lines += ['*NORMAL']
    lines += [f'{e+1},{node+1},'+','.join(f'{v:.12e}' for v in normal)
              for e,(row,normals) in enumerate(zip(case.quads,case.directors)) for node,normal in zip(row,normals)]
    lines += ['*BOUNDARY']
    lines += [f'{node+1},1,6' for node in case.clamped_nodes]
    lines += ['*STEP','*STATIC,SOLVER=SPOOLES','1.,1.,1.e-6,1.']
    forces = airframe_shell_loads(case)
    if np.any(forces):
        lines += ['*CLOAD']
        lines += [f'{i+1},{d+1},{force:.12e}' for i,row in enumerate(forces) for d,force in enumerate(row) if force]
    lines += ['*NODE FILE,OUTPUT=3D','U,RF','*NODE PRINT,NSET=ALLN','U,RF',
              '*EL PRINT,ELSET=ALLE,GLOBAL=YES','S,E,ENER','*END STEP']
    return '\n'.join(lines)+'\n'


def airframe_shell_result(case, native, *, checkpoint=lambda: None):
    x = np.asarray(case.nodes); expanded = native['coordinates']; cells = native['elements']
    expected = expanded_geometry(case)
    coord_error = np.abs(expanded[cells]-expected)
    # FRD geometry passes through single-precision coordinates before E12.5 text.
    # Propagate that half-ULP plus the decimal print interval; no physical tolerance is relaxed.
    single_roundoff = .5*np.abs(np.spacing(expected.astype(np.float32))).astype(float)
    if not np.isfinite(single_roundoff).all(): raise SolveError('Expanded geometry exceeds native coordinate precision.')
    if np.any(coord_error > _rounding(expanded[cells])*1.001 + single_roundoff + np.ptp(x,axis=0).max()*1e-11):
        raise SolveError('Native shell expansion does not match the authored geometry/thickness.')
    # Use exact authored coordinates for quadrature; retain native print bounds
    # when verifying displacement derivatives on thin expanded elements.
    u = native['DISP'][cells]; eps = native['strain']; stress = native['stress']
    patches = element_patches(case)
    E = np.array([p.material.young_modulus_pa for p in patches])[:,None,None]
    nu = np.array([p.material.poisson_ratio for p in patches])[:,None,None]
    mu = E/(2*(1+nu)); lam = E*nu/((1+nu)*(1-2*nu))
    predicted = 2*mu*eps.copy()
    predicted[:,:,:3] += lam*eps[:,:,:3].sum(axis=2)[:,:,None]
    stress_scale = max(float(np.abs(stress).max()),1e-30)
    strain_scale = max(float(np.abs(eps).max()),1e-30)
    energy, native_energy, raw_kin, excess_kin, bound_max, density_error = 0.,0.,0.,0.,0.,0.
    local_rotation,raw_local_rotation,local_rotation_bound=0.,0.,0.
    internal = np.zeros_like(expanded); internal_rounding=np.zeros_like(expanded)
    q = 0
    for k,t in enumerate(G):
        for j,s in enumerate(G):
            for i,r in enumerate(G):
                checkpoint()
                _, dn = shape20((r,s,t))
                jac = np.einsum('eni,nj->eij', expected, dn)
                determinant = np.linalg.det(jac)
                if np.any(determinant <= 0): raise SolveError('Nonpositive expanded shell Jacobian.')
                grad = np.einsum('nj,eji->eni',dn,np.linalg.inv(jac))
                du = np.einsum('eni,enj->eij',u,grad)
                strain = np.column_stack((du[:,0,0],du[:,1,1],du[:,2,2],
                    (du[:,0,1]+du[:,1,0])/2,(du[:,0,2]+du[:,2,0])/2,(du[:,1,2]+du[:,2,1])/2))
                rounding = np.einsum('eni,enj->eij',_rounding(u),np.abs(grad))
                rotation=np.column_stack(((du[:,2,1]-du[:,1,2])/2,
                    (du[:,0,2]-du[:,2,0])/2,(du[:,1,0]-du[:,0,1])/2))
                rotation_rounding=np.column_stack(((rounding[:,2,1]+rounding[:,1,2])/2,
                    (rounding[:,0,2]+rounding[:,2,0])/2,(rounding[:,1,0]+rounding[:,0,1])/2))
                angle=np.linalg.norm(rotation,axis=1); angle_bound=np.linalg.norm(rotation_rounding,axis=1)
                local_rotation=max(local_rotation,float((angle+angle_bound).max()))
                raw_local_rotation=max(raw_local_rotation,float(angle.max()))
                local_rotation_bound=max(local_rotation_bound,float(angle_bound.max()))
                bounds = np.column_stack((rounding[:,0,0],rounding[:,1,1],rounding[:,2,2],
                    (rounding[:,0,1]+rounding[:,1,0])/2,(rounding[:,0,2]+rounding[:,2,0])/2,(rounding[:,1,2]+rounding[:,2,1])/2))
                error = np.abs(strain-eps[:,q])
                raw_kin = max(raw_kin,float(error.max())/strain_scale)
                excess_kin = max(excess_kin,float(np.maximum(error-bounds,0).max())/strain_scale)
                bound_max = max(bound_max,float(bounds.max())/strain_scale)
                tensor = np.zeros((len(cells),3,3)); tensor[:,range(3),range(3)] = stress[:,q,:3]
                for component,(a,b) in enumerate(((0,1),(0,2),(1,2)),3): tensor[:,a,b]=tensor[:,b,a]=stress[:,q,component]
                weights = determinant*W[i]*W[j]*W[k]
                force = np.einsum('eij,enj->eni',tensor,grad)*weights[:,None,None]
                np.add.at(internal,cells.ravel(),force.reshape(-1,3))
                tensor_bounds=np.zeros_like(tensor); tensor_bounds[:,range(3),range(3)]=_rounding(stress[:,q,:3],6)
                for component,(a,b) in enumerate(((0,1),(0,2),(1,2)),3): tensor_bounds[:,a,b]=tensor_bounds[:,b,a]=_rounding(stress[:,q,component],6)
                force_bounds=np.einsum('eij,enj->eni',tensor_bounds,np.abs(grad))*weights[:,None,None]
                np.add.at(internal_rounding,cells.ravel(),force_bounds.reshape(-1,3))
                density = .5*np.sum(stress[:,q]*eps[:,q]*np.array([1,1,1,2,2,2]),axis=1)
                density_error=max(density_error,float(np.abs(density-native['energy'][:,q,0]).max()))
                energy += float(density@weights)
                native_energy += float(native['energy'][:,q,0]@weights)
                q += 1
    loads = airframe_shell_loads(case); force_scale = max(float(np.linalg.norm(loads,axis=1).sum()),1e-30)
    owners=np.full(len(expanded),-1,dtype=int)
    mapping=[0,1,2,3,0,1,2,3,4,5,6,7,4,5,6,7,0,1,2,3]
    for row,cell in zip(case.quads,cells):
        target=np.asarray(row)[mapping]
        if np.any((owners[cell]!=-1)&(owners[cell]!=target)): raise SolveError('Inconsistent shell expansion ownership.')
        owners[cell]=target
    if np.any(owners<0): raise SolveError('Unowned expanded shell nodes.')
    aggregate=np.zeros_like(x); np.add.at(aggregate,owners,native['FORC'])
    force_rounding=_rounding(native['FORC'])
    aggregate_rounding=np.zeros_like(x); np.add.at(aggregate_rounding,owners,force_rounding)
    aggregate_rounding+=_rounding(native['f'],6)
    # CalculiX maps original shell translations from the expanded thickness:
    # Simpson mean at corners and the two-point mean at edge midsides.
    original_u=np.concatenate(((u[:,:4]+4*u[:,16:20]+u[:,4:8])/6,(u[:,8:12]+u[:,12:16])/2),axis=1)
    ub=_rounding(u)
    original_u_bound=np.concatenate(((ub[:,:4]+4*ub[:,16:20]+ub[:,4:8])/6,(ub[:,8:12]+ub[:,12:16])/2),axis=1)
    dat_u=native['u'][np.asarray(case.quads)]
    original_u_bound+=_rounding(dat_u,6)
    exact_expanded=np.empty_like(expanded)
    for cell,xyz in zip(cells,expected): exact_expanded[cell]=xyz
    joint_values,joint_precision=joint_checks(case,native,exact_expanded,owners,checkpoint=checkpoint)
    arms=exact_expanded-x.mean(axis=0)
    moment=np.cross(arms,native['FORC']).sum(axis=0)
    moment_bound=np.sum(np.column_stack((abs(arms[:,1])*force_rounding[:,2]+abs(arms[:,2])*force_rounding[:,1],
        abs(arms[:,2])*force_rounding[:,0]+abs(arms[:,0])*force_rounding[:,2],
        abs(arms[:,0])*force_rounding[:,1]+abs(arms[:,1])*force_rounding[:,0])),axis=0)
    force_error=np.abs(internal-native['FORC'])
    original_force_error=np.abs(aggregate-native['f'])
    length = float(np.ptp(x,axis=0).max()); fixed=np.zeros(len(x),bool); fixed[case.clamped_nodes]=True
    work = float(np.sum(native['u']*loads)/2)
    scale = max(abs(energy),abs(work),1e-30)
    checks = dict(force_balance_relative=float(np.linalg.norm(native['f'].sum(axis=0)))/force_scale,
        moment_balance_relative=float(np.linalg.norm(np.maximum(abs(moment)-moment_bound,0)))/(force_scale*length),
        free_force_relative=float(np.max(np.abs((native['f']-loads)[~fixed]),initial=0))/force_scale,
        fixed_displacement_relative=float(np.max(np.abs(native['u'][fixed]),initial=0))/max(float(np.abs(native['u']).max()),1e-30),
        stress_force_relative=float(np.maximum(force_error-force_rounding-internal_rounding,0).max())/force_scale,
        original_force_relative=float(np.maximum(original_force_error-aggregate_rounding,0).max())/force_scale,
        original_displacement_relative=float(np.maximum(abs(original_u-dat_u)-original_u_bound,0).max())/max(float(np.abs(dat_u).max()),1e-30),
        constitutive_relative=float(np.abs(predicted-stress).max())/stress_scale,
        kinematic_relative=excess_kin,
        energy_work_relative=abs(energy-work)/scale,
        native_energy_relative=abs(native_energy-energy)/scale,
        energy_density_relative=density_error/max(float(np.abs(native['energy']).max()),1e-30))
    vm = np.sqrt(.5*((stress[:,:,0]-stress[:,:,1])**2+(stress[:,:,1]-stress[:,:,2])**2+(stress[:,:,2]-stress[:,:,0])**2)
                 +3*np.sum(stress[:,:,3:]**2,axis=2))
    displacement = np.linalg.norm(native['u'],axis=1)
    # This adapter is explicitly small displacement/strain; exceeding this gate
    # requires nonlinear shell qualification rather than displaying a passed run.
    checks['small_displacement_ratio'] = float(displacement.max())/length
    strain_tensors=eps[:,:,[0,3,4,3,1,5,4,5,2]].reshape(len(cells),27,3,3)
    checks['maximum_principal_strain'] = float(np.abs(np.linalg.eigvalsh(strain_tensors)).max())
    checks['maximum_local_rotation_rad']=local_rotation
    checks.update(joint_values)
    limits = {key:TOLERANCE for key in checks}
    limits['small_displacement_ratio']=limits['maximum_principal_strain']=.01
    limits['maximum_joint_rotation_rad']=.01
    limits['maximum_local_rotation_rad']=.01
    return dict(kind='airframe_shell_result', schema_version='1.0', request_sha256=case_digest(case), units='SI',
        displacement_m=native['u'].tolist(), nodal_force_n=native['f'].tolist(),
        ip_stress_pa=stress.tolist(), ip_von_mises_pa=vm.tolist(),
        element_peak_von_mises_pa=vm.max(axis=1).tolist(), strain_energy_j=energy, external_work_half_j=work,
        checks=checks, limits=limits, passed=all(value <= limits[key] for key,value in checks.items()),
        precision_diagnostics=dict(**joint_precision, kinematic_raw_relative=raw_kin, propagated_displacement_roundoff_relative=bound_max,
            maximum_local_rotation_raw_rad=raw_local_rotation,maximum_local_rotation_roundoff_rad=local_rotation_bound,
            stress_force_raw_relative=float(force_error.max())/force_scale,
            stress_force_roundoff_relative=float((force_rounding+internal_rounding).max())/force_scale,
            original_force_raw_relative=float(original_force_error.max())/force_scale,
            original_force_roundoff_relative=float(aggregate_rounding.max())/force_scale,
            moment_raw_relative=float(np.linalg.norm(moment))/(force_scale*length),
            moment_roundoff_relative=float(np.linalg.norm(moment_bound))/(force_scale*length),
            expanded_geometry_float32_half_ulp_m=float(single_roundoff.max()),
            method='Componentwise FRD E12.5 and DAT E13.6 rounding intervals; FRD geometry float32 conversion interval; exact authored geometry; same residual acceptance tolerance'),
        element_patch=[p.name for p in patches],
        scope='Conforming isotropic curved S8 shell patches and common-node rigid shell joints; zero offset, static linear strain. No contact, fastener, weld strength, composite, buckling, fatigue, large rotation or aircraft qualification.')


def solve_airframe_shell(case, root='runs', *, executable=None, timeout_s=120, cancel_event=None):
    case = AirframeShellCase.model_validate(case.model_dump(mode='json') if isinstance(case,AirframeShellCase) else case)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600: raise ValueError('Timeout must be in (0,3600] seconds.')
    binary = calculix_executable(executable); folder = new_run(case,root,'airframe_shell'); work=folder/'native'; work.mkdir()
    report = dict(schema_version='1.0',kind='airframe_shell_run',backend='calculix',backend_version=CCX_VERSION,
        linear_solver='spooles',
        request_sha256=case_digest(case),executable_sha256=_hash(binary),passed=False,status='failed',
        native_solver_executed=False,native_solver_completed=False,tolerance_relative=TOLERANCE)
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set(): raise InterruptedError('Shell solve canceled.')
    try:
        with native_workspace(work,report) as execution:
            (execution/'model.inp').write_text(render_airframe_shell_deck(case),encoding='ascii')
            _execute([str(binary),'-v'],execution,min(timeout_s,10),'version',solver_name='CalculiX',allowed_exit_codes=(0,201),cancel_event=cancel_event)
            if not re.search(r'\bVersion\s+2\.23\b',_text(execution/'version.stdout.log')): raise SolveError('Shell adapter requires CalculiX 2.23.')
            _execute([str(binary),'-i','model'],execution,timeout_s,'solve',solver_name='CalculiX',cancel_event=cancel_event,
                     on_start=lambda:report.update(native_solver_executed=True))
            log=_text(execution/'solve.stdout.log')
            if '*ERROR' in log.upper() or 'Job finished' not in log or 'spooles solver' not in log.lower(): raise SolveError('Shell SPOOLES solver did not complete cleanly.')
            if _hash(binary) != report['executable_sha256']: raise SolveError('Shell executable changed during run.')
            report['native_solver_completed']=True
        checkpoint(); result=airframe_shell_result(case,read_shell_native(case,work),checkpoint=checkpoint)
        (folder/'result.json').write_text(json.dumps(result,allow_nan=False),encoding='utf-8')
        sizes=[p.stat().st_size for p in folder.rglob('*') if p.is_file()]
        if max(sizes)>MAX_FILE_BYTES or sum(sizes)>MAX_WORK_BYTES: raise SolveError('Completed shell archive exceeds its output budget.')
        report.update(passed=result['passed'],checks=result['checks'],status='physical_checks_passed' if result['passed'] else 'physical_checks_failed')
        if not result['passed']: raise SolveError('Shell physical checks failed.')
        checkpoint()
        return folder
    except Exception as exc:
        report.update(passed=False,status='canceled' if isinstance(exc,InterruptedError) or (cancel_event is not None and cancel_event.is_set()) else 'failed',error=str(exc))
        raise NativeCheckError(str(exc),folder) from exc
    finally:
        seal_run(folder,report)


def read_airframe_shell_run(directory, *, checkpoint=lambda: None):
    root=Path(directory)
    _regular_ancestry(root)
    if root.is_symlink() or not root.is_dir(): raise CaseError('Select a regular shell archive directory.')
    report=_json(_bytes(root/'run.json',128*1024),'run.json')
    if (report.get('schema_version') != '1.0' or report.get('kind') != 'airframe_shell_run' or report.get('backend') != 'calculix' or report.get('backend_version') != '2.23'
            or report.get('linear_solver') != 'spooles'
            or report.get('passed') is not True or report.get('status') != 'physical_checks_passed'
            or report.get('native_solver_executed') is not True or report.get('native_solver_completed') is not True
            or report.get('tolerance_relative') != TOLERANCE or report.get('oversize_artifacts') != [] or report.get('error')
            or not re.fullmatch('[a-f0-9]{64}',str(report.get('executable_sha256')))):
        raise CaseError('Shell archive did not pass native execution and checks.')
    required={'request.json','result.json','native/model.inp','native/model.dat','native/model.frd',
              'native/version.stdout.log','native/version.stderr.log','native/solve.stdout.log','native/solve.stderr.log'}
    files=report.get('files',{})
    if not isinstance(files,dict) or not required <= files.keys() or len(files)>100: raise CaseError('Incomplete shell inventory.')
    total=0
    for name,digest in files.items():
        checkpoint(); part=PurePosixPath(name)
        if part.is_absolute() or str(part)!=name or '..' in part.parts or '\\' in name or ':' in name or not re.fullmatch('[a-f0-9]{64}',str(digest)):
            raise CaseError('Invalid shell archive member.')
        path=root.joinpath(*part.parts)
        _regular_ancestry(path)
        raw=_bytes(path); total+=len(raw)
        if total>MAX_WORK_BYTES or _hash(path)!=digest: raise CaseError('Shell evidence checksum/budget mismatch.')
    case=AirframeShellCase.model_validate_json(_bytes(root/'request.json',16*1024**2))
    if case_digest(case)!=report.get('request_sha256') or _text(root/'native/model.inp')!=render_airframe_shell_deck(case):
        raise CaseError('Shell inputs do not replay.')
    log=_text(root/'native/solve.stdout.log')
    if '*ERROR' in log.upper() or 'Job finished' not in log or 'spooles solver' not in log.lower() or not re.search(r'\bVersion\s+2\.23\b',_text(root/'native/version.stdout.log')):
        raise CaseError('Invalid shell native execution evidence.')
    result=airframe_shell_result(case,read_shell_native(case,root/'native'),checkpoint=checkpoint)
    if not result['passed'] or not _same(result,_json(_bytes(root/'result.json'),'result.json')) or not _same(result['checks'],report.get('checks')):
        raise CaseError('Shell numerical result does not independently replay.')
    return dict(case=case,result=result,report=report,directory=root)


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--case',type=Path,help='Authored AirframeShellCase JSON in SI')
    source.add_argument('--draft',type=Path,help='Curved skin/rib/spar authoring draft JSON')
    source.add_argument('--inspect',type=Path,help='Replay a retained shell run without a solver')
    parser.add_argument('--output',type=Path,default=Path('runs'))
    parser.add_argument('--calculix')
    args=parser.parse_args()
    if args.inspect:
        loaded=read_airframe_shell_run(args.inspect)
        print(json.dumps(loaded['result'],indent=2)); return
    if args.draft:
        from .airframe_shell_models import case_from_airframe_shell_document
        case=case_from_airframe_shell_document(_json(_bytes(args.draft,512*1024),'airframe shell draft'))
    else:
        case=AirframeShellCase.model_validate_json(_bytes(args.case,16*1024**2))
    print(solve_airframe_shell(case,args.output,executable=args.calculix))


if __name__=='__main__': main()
