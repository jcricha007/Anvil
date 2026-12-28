"""Native, conforming layered C3D20 analysis and independent retained-evidence replay."""
import json
import math
import re
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
import numpy as np
from .layered_composite_models import LayeredCompositeCase, compliance, frame, layered_mesh, layered_loads
from .shell_native import shape20, read_shell_native, _rounding
from .shell_models import G, W
from .models import SolveError, CaseError
from .calculix import calculix_executable, CCX_VERSION
from .mystran_native import _execute, _hash, _text, NativeCheckError, MAX_FILE_BYTES, MAX_WORK_BYTES
from .native_workspace import native_workspace
from .engineering_runs import new_run, seal_run
from .io import case_digest
from .beam_archives import _bytes, _json, _same

TOLERANCE=2e-4
SHEAR=np.array([1,1,1,2,2,2])


def tensor(values):
    return np.asarray(values)[...,[0,3,4,3,1,5,4,5,2]].reshape((*np.shape(values)[:-1],3,3))


def components(values):
    return np.stack([values[...,i,j] for i,j in ((0,0),(1,1),(2,2),(0,1),(0,2),(1,2))],axis=-1)


def render_layered_composite_deck(case):
    case=LayeredCompositeCase.model_validate(case.model_dump(mode='json') if isinstance(case,LayeredCompositeCase) else case)
    mesh=layered_mesh(case)
    lines=['*HEADING','ANVIL explicit perfectly bonded layered C3D20 solids - SI m N Pa','*NODE,NSET=ALLN']
    lines += [f'{i+1}, '+', '.join(f'{v:.12e}' for v in xyz) for i,xyz in enumerate(mesh['nodes'])]
    lines += ['*ELEMENT,TYPE=C3D20,ELSET=ALLE']
    for i,row in enumerate(mesh['cells']):
        lines += [f'{i+1}, '+', '.join(str(j+1) for j in row[:15])+',', ', '.join(str(j+1) for j in row[15:])]
    for p,ply in enumerate(case.plies):
        mat=case.materials[ply.material_id]
        lines += [f'*ELSET,ELSET=P{p}']
        ids=(np.flatnonzero(mesh['element_ply']==p)+1).tolist()
        lines += [', '.join(str(i) for i in ids[k:k+16]) for k in range(0,len(ids),16)]
        lines += [f'*MATERIAL,NAME=M{p}','*ELASTIC,TYPE=ENGINEERING CONSTANTS',
            ', '.join(f'{v:.12e}' for v in (mat.E1,mat.E2,mat.E3,mat.nu12,mat.nu13,mat.nu23,mat.G12,mat.G13)),f'{mat.G23:.12e}',
            f'*ORIENTATION,NAME=O{p},SYSTEM=RECTANGULAR',', '.join(f'{v:.12e}' for v in (*ply.axis_1,*ply.axis_2)),
            f'*SOLID SECTION,ELSET=P{p},MATERIAL=M{p},ORIENTATION=O{p}']
    lines+=['*BOUNDARY']+[f'{n+1},1,3' for n in np.flatnonzero(mesh['keys'][:,0]==0)]
    # The pinned Windows 2.23 PaStiX mixed-precision build can finish with large
    # equilibrium residuals on off-axis thin solids. Select the double-precision
    # direct solver in the retained deck; never accept those residuals instead.
    lines+=['*STEP','*STATIC,SOLVER=SPOOLES','1.,1.,1.e-6,1.','*CLOAD']
    loads=layered_loads(case,mesh)
    lines += [f'{i+1},{d+1},{v:.12e}' for i,row in enumerate(loads) for d,v in enumerate(row) if v]
    lines += ['*NODE FILE','U,RF','*NODE PRINT,NSET=ALLN','U,RF','*EL PRINT,ELSET=ALLE,GLOBAL=YES','S,E,ENER','*END STEP']
    return '\n'.join(lines)+'\n'


def read_layered_composite_native(case,work):
    mesh=layered_mesh(case)
    # The shared parser reads actual C3D20 fields and exactly 27 unsmoothed IPs.
    native=read_shell_native(SimpleNamespace(nodes=mesh['nodes'],quads=mesh['cells']),work)
    active=False;ids=[]
    for line in _text(Path(work)/'model.frd').splitlines():
        if line.strip().startswith('2C'):active=True
        elif active and line.startswith(' -3'):break
        elif active and line.startswith(' -1'):ids.append(int(line[3:13]))
    if ids!=list(range(1,len(mesh['nodes'])+1)):raise SolveError('Layered native node IDs changed.')
    return native


def layered_composite_result(case,native,*,checkpoint=lambda:None):
    mesh=layered_mesh(case); x=mesh['nodes']; cells=mesh['cells']; owner=mesh['element_ply']
    if not np.array_equal(native['elements'],cells) or native['coordinates'].shape!=x.shape:
        raise SolveError('Native layered connectivity does not match the conforming authored mesh.')
    # CalculiX frd.c converts coordinates to float32 before its E12.5 text
    # conversion. Account for both distinct quantizations, not a looser gate.
    coord_bounds=_rounding(native['coordinates'])+.5*abs(np.spacing(x.astype(np.float32))).astype(float)
    if np.any(abs(native['coordinates']-x)>coord_bounds*1.001+np.ptp(x,axis=0).max()*1e-11):
        raise SolveError('Native layered geometry does not match the authored plies.')
    axes=np.array([frame(p.axis_1,p.axis_2) for p in case.plies])[owner]
    eps=native['strain']; stress=native['stress']; u=native['u'][cells]
    eps_local=components(np.einsum('eji,eqjk,ekl->eqil',axes,tensor(eps),axes))
    stress_local=components(np.einsum('eji,eqjk,ekl->eqil',axes,tensor(stress),axes))
    stiffness=np.array([np.linalg.inv(compliance(case.materials[p.material_id])) for p in case.plies])[owner]
    predicted=np.einsum('eij,eqj->eqi',stiffness,eps_local*SHEAR)
    stress_scale=max(float(abs(stress_local).max()),1e-30); strain_scale=max(float(abs(eps).max()),1e-30)
    internal=np.zeros_like(x); internal_rounding=np.zeros_like(x)
    energy=0.; native_energy=0.; density_error=0.; excess_kin=0.; raw_kin=0.; bound_max=0.; rotation_max=0.; q=0
    for k,t in enumerate(G):
        for j,s in enumerate(G):
            for i,r in enumerate(G):
                checkpoint(); _,dn=shape20((r,s,t)); jac=np.einsum('eni,nj->eij',x[cells],dn)
                determinant=np.linalg.det(jac)
                if np.any(determinant<=0): raise SolveError('Nonpositive layered solid Jacobian.')
                grad=np.einsum('nj,eji->eni',dn,np.linalg.inv(jac)); du=np.einsum('eni,enj->eij',u,grad)
                rotation=np.column_stack((du[:,2,1]-du[:,1,2],du[:,0,2]-du[:,2,0],du[:,1,0]-du[:,0,1]))/2
                rotation_max=max(rotation_max,float(np.linalg.norm(rotation,axis=1).max()))
                strain=components((du+du.transpose(0,2,1))/2)
                bounds3=np.einsum('eni,enj->eij',_rounding(u,6),abs(grad))
                bounds=components((bounds3+bounds3.transpose(0,2,1))/2)+_rounding(eps[:,q],6)
                error=abs(strain-eps[:,q]); raw_kin=max(raw_kin,float(error.max())/strain_scale)
                excess_kin=max(excess_kin,float(np.maximum(error-bounds,0).max())/strain_scale)
                bound_max=max(bound_max,float(bounds.max())/strain_scale)
                weight=determinant*W[i]*W[j]*W[k]
                force=np.einsum('eij,enj->eni',tensor(stress[:,q]),grad)*weight[:,None,None]
                np.add.at(internal,cells.ravel(),force.reshape(-1,3))
                force_bound=np.einsum('eij,enj->eni',tensor(_rounding(stress[:,q],6)),abs(grad))*weight[:,None,None]
                np.add.at(internal_rounding,cells.ravel(),force_bound.reshape(-1,3))
                density=.5*np.sum(stress[:,q]*eps[:,q]*SHEAR,axis=1)
                density_error=max(density_error,float(abs(density-native['energy'][:,q,0]).max()))
                energy+=float(density@weight); native_energy+=float(native['energy'][:,q,0]@weight); q+=1
    loads=layered_loads(case,mesh); scale=max(float(np.linalg.norm(loads,axis=1).sum()),1e-30)
    fixed=mesh['keys'][:,0]==0; length=float(np.ptp(x,axis=0).max())
    work=float(np.sum(native['u']*loads)/2); escale=max(abs(energy),abs(work),1e-30)
    force_bounds=_rounding(native['f'],6); arms=x-x.mean(axis=0)
    moment=np.cross(arms,native['f']).sum(axis=0)
    moment_bound=np.sum(np.column_stack((abs(arms[:,1])*force_bounds[:,2]+abs(arms[:,2])*force_bounds[:,1],
        abs(arms[:,2])*force_bounds[:,0]+abs(arms[:,0])*force_bounds[:,2],abs(arms[:,0])*force_bounds[:,1]+abs(arms[:,1])*force_bounds[:,0])),axis=0)
    checks=dict(constitutive_relative=float(abs(predicted-stress_local).max())/stress_scale,
        kinematic_relative=excess_kin,
        stress_force_relative=float(np.maximum(abs(internal-native['f'])-internal_rounding-force_bounds,0).max())/scale,
        force_balance_relative=float(np.linalg.norm(native['f'].sum(axis=0)))/scale,
        moment_balance_relative=float(np.linalg.norm(np.maximum(abs(moment)-moment_bound,0)))/(scale*length),
        free_force_relative=float(abs((native['f']-loads)[~fixed]).max(initial=0))/scale,
        fixed_displacement_relative=float(abs(native['u'][fixed]).max(initial=0))/max(float(abs(native['u']).max()),1e-30),
        frd_displacement_relative=float(np.maximum(abs(native['DISP']-native['u'])-_rounding(native['DISP'])-_rounding(native['u'],6),0).max())/max(float(abs(native['u']).max()),1e-30),
        frd_force_relative=float(np.maximum(abs(native['FORC']-native['f'])-_rounding(native['FORC'])-force_bounds,0).max())/scale,
        energy_work_relative=abs(energy-work)/escale,
        native_energy_relative=abs(native_energy-energy)/escale,
        energy_density_relative=density_error/max(float(abs(native['energy']).max()),1e-30),
        maximum_infinitesimal_rotation_rad=rotation_max,
        small_displacement_ratio=float(np.linalg.norm(native['u'],axis=1).max())/length,
        maximum_principal_strain=float(abs(np.linalg.eigvalsh(tensor(eps))).max()))
    limits={key:TOLERANCE for key in checks}
    limits['small_displacement_ratio']=limits['maximum_principal_strain']=limits['maximum_infinitesimal_rotation_rad']=.01
    ply_review=[]
    for p,ply in enumerate(case.plies):
        values=stress_local[owner==p]
        ply_review.append(dict(ply=p,material_id=ply.material_id,minimum_stress_local_pa=values.min(axis=(0,1)).tolist(),
            maximum_stress_local_pa=values.max(axis=(0,1)).tolist(),element_count=int(np.sum(owner==p))))
    return dict(kind='layered_composite_result',schema_version='1.0',request_sha256=case_digest(case),units='SI',
        tensor_components=['11','22','33','12','13','23'],strain_shear_convention='tensor',
        element_ply=owner.tolist(),ply_material_ids=[p.material_id for p in case.plies],
        nodes_m=x.tolist(),elements=cells.tolist(),displacement_m=native['u'].tolist(),nodal_force_n=native['f'].tolist(),
        ip_stress_pa=stress.tolist(),ip_strain=eps.tolist(),ip_stress_local_pa=stress_local.tolist(),ip_strain_local=eps_local.tolist(),
        ply_review=ply_review,strain_energy_j=energy,external_work_half_j=work,checks=checks,limits=limits,
        passed=all(value<=limits[key] for key,value in checks.items()),
        precision_diagnostics=dict(kinematic_raw_relative=raw_kin,propagated_displacement_roundoff_relative=bound_max,
            method='Componentwise DAT E13.6 and FRD E12.5 half-last-place intervals; exact authored geometry; unchanged residual tolerance'),
        scope='Small-displacement linear static rectangular laminate solid panel; conforming C3D20 plies are perfectly bonded. '
            'Unaveraged 27-point ply tensors. No delamination, damage, buckling, fatigue, strength allowables or aircraft qualification.')


def solve_layered_composite(case, root='runs', *, executable=None, timeout_s=120, cancel_event=None):
    case = LayeredCompositeCase.model_validate(case.model_dump(mode='json') if isinstance(case,LayeredCompositeCase) else case)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600: raise ValueError('Timeout must be in (0,3600] seconds.')
    binary = calculix_executable(executable); folder = new_run(case,root,'layered-composite'); work=folder/'native'; work.mkdir()
    report = dict(schema_version='1.0',kind='layered_composite_run',backend='calculix',backend_version=CCX_VERSION,
        request_sha256=case_digest(case),executable_sha256=_hash(binary),passed=False,status='failed',
        native_solver_executed=False,native_solver_completed=False,tolerance_relative=TOLERANCE)
    def checkpoint():
        if cancel_event is not None and cancel_event.is_set(): raise InterruptedError('Layered composite solve canceled.')
    try:
        with native_workspace(work,report) as execution:
            (execution/'model.inp').write_text(render_layered_composite_deck(case),encoding='ascii')
            _execute([str(binary),'-v'],execution,min(timeout_s,10),'version',solver_name='CalculiX',allowed_exit_codes=(0,201),cancel_event=cancel_event)
            if not re.search(r'\bVersion\s+2\.23\b',_text(execution/'version.stdout.log')): raise SolveError('Layered composite adapter requires CalculiX 2.23.')
            _execute([str(binary),'-i','model'],execution,timeout_s,'solve',solver_name='CalculiX',cancel_event=cancel_event,
                     on_start=lambda:report.update(native_solver_executed=True))
            log=_text(execution/'solve.stdout.log')
            if '*ERROR' in log.upper() or 'Job finished' not in log: raise SolveError('Layered composite solver did not complete cleanly.')
            if _hash(binary) != report['executable_sha256']: raise SolveError('Layered composite executable changed during run.')
            report['native_solver_completed']=True
        checkpoint(); result=layered_composite_result(case,read_layered_composite_native(case,work),checkpoint=checkpoint)
        (folder/'result.json').write_text(json.dumps(result,allow_nan=False),encoding='utf-8')
        sizes=[p.stat().st_size for p in folder.rglob('*') if p.is_file()]
        if max(sizes)>MAX_FILE_BYTES or sum(sizes)>MAX_WORK_BYTES: raise SolveError('Completed layered composite archive exceeds its output budget.')
        report.update(passed=result['passed'],checks=result['checks'],status='physical_checks_passed' if result['passed'] else 'physical_checks_failed')
        if not result['passed']: raise SolveError('Layered composite physical checks failed.')
        checkpoint()
        return folder
    except Exception as exc:
        report.update(passed=False,status='canceled' if isinstance(exc,InterruptedError) or (cancel_event is not None and cancel_event.is_set()) else 'failed',error=str(exc))
        raise NativeCheckError(str(exc),folder) from exc
    finally:
        seal_run(folder,report)


def _ordinary(path):
    """Reject links and Windows reparse points in the complete raw ancestry."""
    path=Path(path).absolute()
    for part in (path,*path.parents):
        metadata=part.lstat()
        if part.is_symlink() or getattr(metadata,'st_file_attributes',0)&0x400:
            raise CaseError('Linked or reparse-point layered evidence is not accepted.')


def read_layered_composite_run(directory, *, checkpoint=lambda: None):
    root=Path(directory)
    _ordinary(root);_ordinary(root/'run.json')
    if root.is_symlink() or not root.is_dir(): raise CaseError('Select a regular layered composite archive directory.')
    report=_json(_bytes(root/'run.json',128*1024),'run.json')
    if (report.get('schema_version') != '1.0' or report.get('kind') != 'layered_composite_run' or report.get('backend') != 'calculix' or report.get('backend_version') != '2.23'
            or report.get('passed') is not True or report.get('status') != 'physical_checks_passed'
            or report.get('native_solver_executed') is not True or report.get('native_solver_completed') is not True
            or report.get('tolerance_relative') != TOLERANCE or report.get('oversize_artifacts') != [] or report.get('error')
            or not re.fullmatch('[a-f0-9]{64}',str(report.get('executable_sha256')))):
        raise CaseError('Layered composite archive did not pass native execution and checks.')
    required={'request.json','result.json','native/model.inp','native/model.dat','native/model.frd',
              'native/version.stdout.log','native/version.stderr.log','native/solve.stdout.log','native/solve.stderr.log'}
    files=report.get('files',{})
    if not isinstance(files,dict) or not required <= files.keys() or len(files)>100: raise CaseError('Incomplete layered composite inventory.')
    total=0
    for name,digest in files.items():
        checkpoint(); part=PurePosixPath(name)
        if part.is_absolute() or str(part)!=name or '..' in part.parts or '\\' in name or ':' in name or not re.fullmatch('[a-f0-9]{64}',str(digest)):
            raise CaseError('Invalid layered composite archive member.')
        path=root.joinpath(*part.parts)
        _ordinary(path)
        raw=_bytes(path); total+=len(raw)
        if total>MAX_WORK_BYTES or _hash(path)!=digest: raise CaseError('Layered composite evidence checksum/budget mismatch.')
    case=LayeredCompositeCase.model_validate_json(_bytes(root/'request.json',16*1024**2))
    if case_digest(case)!=report.get('request_sha256') or _text(root/'native/model.inp')!=render_layered_composite_deck(case):
        raise CaseError('Layered composite inputs do not replay.')
    log=_text(root/'native/solve.stdout.log')
    if '*ERROR' in log.upper() or 'Job finished' not in log or not re.search(r'\bVersion\s+2\.23\b',_text(root/'native/version.stdout.log')):
        raise CaseError('Invalid layered composite native execution evidence.')
    result=layered_composite_result(case,read_layered_composite_native(case,root/'native'),checkpoint=checkpoint)
    if not result['passed'] or not _same(result,_json(_bytes(root/'result.json'),'result.json')) or not _same(result['checks'],report.get('checks')):
        raise CaseError('Layered composite numerical result does not independently replay.')
    return dict(case=case,result=result,report=report,directory=root)


def main():
    import argparse
    from .layered_composite_models import case_from_layered_composite_document
    parser=argparse.ArgumentParser(description=__doc__)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--case',type=Path);source.add_argument('--draft',type=Path);source.add_argument('--inspect',type=Path)
    parser.add_argument('--output',type=Path,default=Path('runs'));parser.add_argument('--calculix')
    args=parser.parse_args()
    if args.inspect:
        loaded=read_layered_composite_run(args.inspect)
        print(json.dumps(dict(directory=str(loaded['directory']),checks=loaded['result']['checks'],ply_review=loaded['result']['ply_review']),indent=2));return
    case=case_from_layered_composite_document(_json(_bytes(args.draft,128*1024),'draft')) if args.draft else LayeredCompositeCase.model_validate_json(_bytes(args.case,128*1024))
    print(solve_layered_composite(case,args.output,executable=args.calculix))


if __name__=='__main__':main()
