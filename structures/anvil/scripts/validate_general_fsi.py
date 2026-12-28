"""Windows native nonplanar-patch integration, not aircraft FSI qualification."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import numpy as np


def reference_cases():
    from anvil.solids import EDGES, FACES, SolidCase, SolidMesh, SolidSupport
    from anvil.models import Material
    # Twenty-four conforming C3D10 tetrahedra. A faceted curved top has a
    # 5 mm crown; the linear CFD wall coincides with its nine corner nodes.
    points=[]; lattice={}
    for k,j,i in itertools.product(range(2),range(3),range(3)):
        lattice[i,j,k]=len(points)
        points.append((i/2,j/2,k*(.1+(.005 if i==j==1 else 0))))
    cells=[]; edge_nodes={}
    for i,j in itertools.product(range(2),range(2)):
        for perm in itertools.permutations(range(3)):
            q=np.array([i,j,0]); ids=[lattice[tuple(q)]]
            for axis in perm:
                q=q.copy();q[axis]+=1;ids.append(lattice[tuple(q)])
            x=np.asarray([points[n] for n in ids])
            if np.linalg.det((x[1:]-x[0]).T)<0:ids[0],ids[1]=ids[1],ids[0]
            mids=[]
            for a,b in EDGES:
                edge=tuple(sorted((ids[a],ids[b])))
                if edge not in edge_nodes:
                    edge_nodes[edge]=len(points);points.append(tuple((np.asarray(points[edge[0]])+points[edge[1]])/2))
                mids.append(edge_nodes[edge])
            cells.append(tuple(ids+mids))
    top=[]; bottom=[]
    for e,row in enumerate(cells):
        for face,local in enumerate(FACES,1):
            xyz=np.asarray([points[row[n]] for n in local[:3]])
            if (xyz[:,2]>=.1-1e-12).all():top.append((e,face))
            if np.max(np.abs(xyz[:,2]))<1e-12:bottom.append((e,face))
    mesh=SolidMesh(nodes=points,tetrahedra=cells,face_regions={'interface':top,'bottom':bottom})
    fixed=set(mesh.region_nodes('bottom'))
    fixed.update(n for n in mesh.region_nodes('interface') if min(points[n][0],1-points[n][0],points[n][1],1-points[n][1])<1e-12)
    solid=SolidCase(name='Curved patch native FSI integration',mesh=mesh,
        material=Material(young_modulus_pa=1e7,poisson_ratio=0),supports=[SolidSupport(node=n) for n in sorted(fixed)])
    corners=sorted({cells[e][n] for e,f in top for n in FACES[f-1][:3]})
    lookup={n:i for i,n in enumerate(corners)}
    triangles=[tuple(lookup[cells[e][n]] for n in FACES[f-1][:3]) for e,f in top]
    vertices=[points[n] for n in corners]+[(.5,.5,1.1)]; apex=len(vertices)-1
    tetra=[(*tri,apex) for tri in triangles]
    edge_count={}
    for tri in triangles:
        for a,b in zip(tri,(*tri[1:],tri[0])):
            key=tuple(sorted((a,b)));edge_count.setdefault(key,[]).append((a,b))
    far=[(a,apex,b) for values in edge_count.values() if len(values)==1 for a,b in values]
    lines=['NDIME= 3',f'NELEM= {len(tetra)}']+['10 '+' '.join(map(str,t))+f' {i}' for i,t in enumerate(tetra)]
    lines+=[f'NPOIN= {len(vertices)}']+[' '.join(map(str,p))+f' {i}' for i,p in enumerate(vertices)]
    lines+=['NMARK= 2','MARKER_TAG= interface',f'MARKER_ELEMS= {len(triangles)}']+['5 '+' '.join(map(str,t)) for t in triangles]
    lines+=['MARKER_TAG= farfield',f'MARKER_ELEMS= {len(far)}']+['5 '+' '.join(map(str,t)) for t in far]
    return ('\n'.join(lines)+'\n').encode(),solid


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--source-mode',choices=['canonical','capsule'],default='capsule')
    parser.add_argument('--failure-checks',action='store_true')
    for name in ('su2-cfd','su2-def','calculix'):parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    # Load native dependencies before SciPy/Qt changes DLL search ordering.
    import gmsh,pyccx
    from whisper.models import AnalysisCase,ConvergenceCriteria
    from whisper.preparation import ExternalFlowRecipe,prepare_3d
    from whisper.standalone_windows import execute_prepared
    from whisper.pressure_exchange import export_pressure
    from anvil.general_fsi import GeneralFSISettings
    from anvil.general_fsi_native import prepare_general_fsi,run_general_fsi,read_general_fsi_run
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    raw,solid=reference_cases();(root/'mesh.su2').write_bytes(raw)
    flow=AnalysisCase(case_id='general-fsi-curved-patch',backend='su2',fidelity=2,physics_recipe='steady-3d-euler',
        geometry=dict(uri='mesh.su2',sha256=hashlib.sha256(raw).hexdigest(),length_unit='m',
            coordinates=dict(forward='-x',up='+z'),boundary_names=['interface']),
        reference=dict(area_m2=1,length_m=1,moment_center_m=(0,0,0)),
        atmosphere=dict(altitude_m=0,pressure_pa=101325,temperature_k=288.15,
            density_kg_m3=101325/(287.058*288.15),dynamic_viscosity_pa_s=1.7894e-5),
        flow=dict(mach=.3,angle_of_attack_deg=0))
    (root/'case.json').write_text(flow.model_dump_json(indent=2))
    (root/'solid-case.json').write_text(solid.model_dump_json(indent=2))
    recipe=ExternalFlowRecipe(walls=['interface'],farfield=['farfield'],iterations=5000,convergence_residual_log10=-12)
    (root/'recipe.json').write_text(recipe.model_dump_json(indent=2))
    prepared=prepare_3d(root/'case.json',recipe,root/'prepared')
    if args.source_mode=='canonical':
        execute_prepared(prepared,root/'baseline',executable=args.su2_cfd,timeout_seconds=300)
    else:
        from whisper.legacy_owned_run import execute_saved_case
        from whisper.workbench.cfd_run import update_config
        saved=root/'saved';saved.mkdir()
        config=update_config((prepared/'native/case.cfg').read_text(),{'CFL_NUMBER':'2.5'}).encode('ascii')
        (saved/'case.cfg').write_bytes(config);(saved/'mesh.su2').write_bytes(raw)
        (saved/'case.json').write_text(json.dumps(dict(config_sha256=hashlib.sha256(config).hexdigest(),
            mesh=dict(sha256=hashlib.sha256(raw).hexdigest()),
            boundaries=dict(wall=['interface'],farfield=['farfield'],symmetry=[]))))
        execute_saved_case(saved/'case.cfg',root/'baseline',executable=args.su2_cfd,
            confirmed_mesh_frame=True,timeout_seconds=300)
    export_pressure(root/'baseline',root/'pressure',marker='interface',reference_pressure_pa=100325,
                    criteria=ConvergenceCriteria(),allow_initially_converged=True)
    settings=GeneralFSISettings(region='interface',solver_timeout_s=300,total_timeout_s=3600)
    pair=prepare_general_fsi(root/'pressure',solid,recipe if args.source_mode=='canonical' else None,settings,root/'pair',
        su2_cfd=args.su2_cfd,su2_def=args.su2_def,calculix=args.calculix)
    report=run_general_fsi(pair)
    if report!=read_general_fsi_run(pair):raise RuntimeError('Native general FSI evidence did not independently reopen.')
    first=json.loads((pair/'iteration-0001/pressure.json').read_text())
    final=json.loads((pair/f"iteration-{report['iterations']:04d}"/'pressure.json').read_text())
    committed=json.loads((pair/'committed.json').read_text())
    displacement=float(np.linalg.norm(committed['solid_displacement_m']))
    feedback=float(np.linalg.norm(np.asarray(final['absolute_pressure_pa'])-first['absolute_pressure_pa']))
    acceptance=dict(passed=bool(report['passed'] and displacement>1e-10 and feedback>1e-6 and report['rollbacks']>0),
        iterations=report['iterations'],rollbacks=report['rollbacks'],checks=report['checks'],
        displacement_norm_m=displacement,pressure_feedback_norm_pa=feedback,
        interface_nonplanarity_m=float(np.ptp(np.asarray(first['points_m'])[:,2])),
        replay_passed=True,source_mode=args.source_mode,
        scope='native coarse faceted curved patch integration, not mesh-converged aircraft FSI')
    if args.failure_checks:
        acceptance['native_failure_checks']=failure_checks(root,solid,recipe if args.source_mode=='canonical' else None,
            settings,dict(su2_cfd=args.su2_cfd,su2_def=args.su2_def,calculix=args.calculix))
    (root/'acceptance.json').write_text(json.dumps(acceptance,indent=2)+'\n')
    print(json.dumps(acceptance,indent=2))
    if not acceptance['passed']:raise RuntimeError('Curved native proof lacked feedback, deformation or convergence.')


def failure_checks(root,solid,recipe,settings,binaries):
    from anvil.general_fsi_native import prepare_general_fsi,run_general_fsi,read_general_fsi_run
    checks={}
    for mode in ('cancel','deadline','displacement_limit','iteration_limit'):
        values=settings.model_dump()
        if mode=='deadline':values['total_timeout_s']=.001
        if mode=='displacement_limit':values['max_displacement_fraction']=1e-10
        if mode=='iteration_limit':values['max_iterations']=2
        pair=prepare_general_fsi(root/'pressure',solid,recipe,values,root/('pair-'+mode),**binaries)
        class CancelInNativeCFD:
            triggered=False
            def is_set(self):
                log=pair/'iteration-0001/cfd/stdout.log'
                self.triggered=log.is_file() and log.stat().st_size>0
                return self.triggered
        cancel=CancelInNativeCFD() if mode=='cancel' else None
        try:run_general_fsi(pair,cancel_event=cancel)
        except (ValueError,RuntimeError,InterruptedError,TimeoutError):pass
        else:raise AssertionError('Invalid native trial unexpectedly passed: '+mode)
        report=json.loads((pair/'run.json').read_text())
        if report['passed'] or report['status']!=('canceled' if mode=='cancel' else 'failed'):
            raise AssertionError('Native failure incorrectly accepted: '+mode)
        try:read_general_fsi_run(pair)
        except ValueError:pass
        else:raise AssertionError('Failed native run reopened as accepted.')
        if mode=='cancel':
            if not cancel.triggered:raise AssertionError('Native cancellation was not reached.')
            owner=json.loads((pair/'iteration-0001/cfd/terminal.json').read_text()) if recipe is None else json.loads((pair/'iteration-0001/cfd/owner.json').read_text())
            if not owner['cleanup_verified'] or owner['status'] not in ('cancelled','canceled'):
                raise AssertionError('Owned canceled CFD child was not reaped.')
        checks[mode]=dict(passed=True,status=report['status'],error=report['error'])
    return checks


if __name__=='__main__':main()
