"""Native SU2 8.5 / Gmsh 4.15.2 / CalculiX 2.23 pressure-patch acceptance.

Run from an environment with WHISPER, ANVIL and the shared Windows process owner.
All solver files and a machine-readable acceptance report are retained.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np


def fluid_mesh(n=24, nz=3):
    points=[(i/n,j/n,.1+k/nz) for k in range(nz+1) for j in range(n+1) for i in range(n+1)]
    def node(i,j,k):return k*(n+1)**2+j*(n+1)+i
    cells=[]; wall=[]; outer=[]
    for k in range(nz):
        for j in range(n):
            for i in range(n):
                c=[node(i,j,k),node(i+1,j,k),node(i+1,j+1,k),node(i,j+1,k),
                   node(i,j,k+1),node(i+1,j,k+1),node(i+1,j+1,k+1),node(i,j+1,k+1)]
                cells.append(c)
                if k==0:wall.append([c[a] for a in (0,3,2,1)])
                if k==nz-1:outer.append([c[a] for a in (4,5,6,7)])
                if i==0:outer.append([c[a] for a in (0,4,7,3)])
                if i==n-1:outer.append([c[a] for a in (1,2,6,5)])
                if j==0:outer.append([c[a] for a in (0,1,5,4)])
                if j==n-1:outer.append([c[a] for a in (3,7,6,2)])
    lines=['NDIME= 3',f'NELEM= {len(cells)}']
    lines += ['12 '+' '.join(map(str,c))+f' {i}' for i,c in enumerate(cells)]
    lines += [f'NPOIN= {len(points)}']+[' '.join(map(str,p))+f' {i}' for i,p in enumerate(points)]
    lines += ['NMARK= 2']
    for name,faces in [('interface',wall),('farfield',outer)]:
        lines += [f'MARKER_TAG= {name}',f'MARKER_ELEMS= {len(faces)}']
        lines += ['9 '+' '.join(map(str,f)) for f in faces]
    return ('\n'.join(lines)+'\n').encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--su2',required=True); parser.add_argument('--calculix',required=True)
    args=parser.parse_args(); root=args.output.resolve();root.mkdir(exist_ok=False,parents=True)
    from whisper.models import AnalysisCase,ConvergenceCriteria
    from whisper.preparation import ExternalFlowRecipe,prepare_3d
    from whisper.standalone_windows import execute_prepared
    from whisper.su2_results import assess_su2_run
    from whisper.pressure_exchange import export_pressure
    from anvil.solids import SolidGeometry,SolidMesh,SolidCase,SolidSupport
    from anvil.models import Material
    from anvil.solid_meshing import mesh_solid
    from anvil.cfd_transfer import run_one_way,read_one_way_run,build_operator
    raw=fluid_mesh();(root/'mesh.su2').write_bytes(raw)
    case=AnalysisCase(case_id='pressure-patch',backend='su2',fidelity=2,physics_recipe='steady-3d-euler',
        geometry=dict(uri='mesh.su2',sha256=hashlib.sha256(raw).hexdigest(),length_unit='m',
                      coordinates=dict(forward='-x',up='+z'),boundary_names=['interface']),
        reference=dict(area_m2=1,length_m=1,moment_center_m=(0,0,0)),
        atmosphere=dict(altitude_m=0,pressure_pa=101325,temperature_k=288.15,
                        density_kg_m3=101325/(287.058*288.15),dynamic_viscosity_pa_s=1.7894e-5),
        flow=dict(mach=.3,angle_of_attack_deg=0))
    (root/'case.json').write_text(case.model_dump_json(indent=2))
    package=prepare_3d(root/'case.json',ExternalFlowRecipe(walls=['interface'],farfield=['farfield'],iterations=120),root/'prepared')
    record=execute_prepared(package,root/'cfd-run',executable=args.su2,timeout_seconds=120)
    print('Native SU2:',record.status,flush=True)
    # Uniform flow starts at roundoff; residual DROP is inapplicable. Require
    # every equation <= -6 and force/moment stability under explicit criteria.
    criteria=ConvergenceCriteria(min_density_residual_drop=0)
    assessment=assess_su2_run(root/'cfd-run',criteria)
    (root/'assessment.json').write_text(assessment.model_dump_json(indent=2))
    print([(g.name,g.measured) for g in assessment.quality_gates if not g.passed],flush=True)
    packet=export_pressure(root/'cfd-run',root/'pressure',marker='interface',reference_pressure_pa=100325,criteria=criteria,allow_initially_converged=True)
    folder=mesh_solid(SolidGeometry(length_m=1,width_m=1,height_m=.1,mesh_size_m=.25),root/'fea')
    mesh=SolidMesh.model_validate_json((folder/'mesh.json').read_text())
    case=SolidCase(mesh=mesh,material=Material(young_modulus_pa=1e7,poisson_ratio=0),
                   supports=[SolidSupport(node=i) for i in mesh.region_nodes('zmin')])
    (root/'solid-case.json').write_text(case.model_dump_json(indent=2))
    solved=run_one_way(root/'pressure',case,'zmax',root/'fea',executable=args.calculix)
    loaded=read_one_way_run(solved)
    h=build_operator(packet['points_m'],packet['triangles'],mesh,'zmax')
    u=h@np.asarray(loaded['result']['displacement_m'])
    exact=-1000*.1/1e7
    error=abs(float(u[:,2].mean())/exact-1)
    audit=json.loads((solved/'transfer.json').read_text())
    report=dict(passed=error<.02,native_su2_status=record.status,
        native_calculix_passed=loaded['result']['passed'],expected_mean_displacement_m=exact,
        mean_displacement_m=float(u[:,2].mean()),relative_displacement_error=error,
        force_n=audit['target_force_n'],moment_nm=audit['target_moment_nm'],
        cfd_points=len(packet['points_m']),solid_nodes=len(mesh.nodes),solid_elements=len(mesh.tetrahedra),
        archive=str(solved),scope='uniform inviscid pressure on planar patch; not aircraft aeroelastic qualification')
    (root/'acceptance.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
    if not report['passed']:raise RuntimeError('Native pressure patch failed its 2% displacement criterion.')


if __name__=='__main__':main()
