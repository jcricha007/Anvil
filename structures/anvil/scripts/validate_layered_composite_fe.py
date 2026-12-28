"""Run retained native membrane, bending, off-axis and refinement benchmarks."""
import argparse
import json
from pathlib import Path
import numpy as np
from anvil.layered_composite_models import LayeredCompositeCase,example_case,layered_loads
from anvil.layered_composite_native import solve_layered_composite,read_layered_composite_run
from anvil.composite_laminates import LaminateRequest,laminate_stiffness


def benchmark_case(angles,load,nx,through=1):
    data=example_case().model_dump(mode='json')
    data.update(length_m=1.,width_m=.04,nx=nx,ny=2,tip_force_n=[.1,0,0] if load=='membrane' else [0,0,-.0001])
    data['plies']=data['plies'][:len(angles)]
    for ply,angle in zip(data['plies'],angles):
        t=np.radians(angle);ply.update(axis_1=[np.cos(t),np.sin(t),0],axis_2=[-np.sin(t),np.cos(t),0],through_elements=through)
    return LayeredCompositeCase.model_validate(data)


def thin_flexibility(case,angles):
    materials={key:dict(name=m.name,source=m.source,e1_pa=m.E1,e2_pa=m.E2,g12_pa=m.G12,nu12=m.nu12) for key,m in case.materials.items()}
    section=LaminateRequest(materials=materials,plies=[dict(material=p.material_id,thickness_m=p.thickness_m,angle_deg=a) for p,a in zip(case.plies,angles)])
    a,b,d,_=laminate_stiffness(section)
    return np.linalg.inv(np.block([[a,b],[b,d]]))


def thin_reference(case,angles,load):
    flexibility=thin_flexibility(case,angles)
    force=np.linalg.norm(case.tip_force_n)
    return force*case.length_m/case.width_m*flexibility[0,0] if load=='membrane' else force*case.length_m**3/(3*case.width_m)*flexibility[3,3]


def validate(output,executable=None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);rows=[]
    def execute(case):
        path=solve_layered_composite(case,output,executable=executable)
        result=read_layered_composite_run(path)['result']
        return path,result,2*result['external_work_half_j']/np.linalg.norm(case.tip_force_n)
    for angles in [(0,90,90,0),(30,-30,-30,30)]:
        for load in ('membrane','bending'):
            refinement=[]
            for nx in (4,8,16,32):
                case=benchmark_case(angles,load,nx);path,result,actual=execute(case);reference=thin_reference(case,angles,load)
                row=dict(stack=list(angles),load=load,nx=nx,ny=case.ny,through_elements_per_ply=1,
                    native_run=path.name,native_load_weighted_tip_displacement_m=actual,thin_clt_reference_m=reference,
                    relative_error=abs(actual/reference-1),physical_checks=result['checks'])
                rows.append(row);refinement.append(row);print(f'{angles} {load} nx={nx}: {row["relative_error"]:.6g}',flush=True)
            # These compare a finite-width clamped 3-D strip to the thin free-
            # transverse-resultant beam limit. End/edge layers are real effects.
            limit=.005 if load=='membrane' else (.001 if angles[0]==0 else .05)
            assert refinement[-1]['relative_error']<limit,refinement[-1]
            if load=='bending':assert all(a['relative_error']>b['relative_error'] for a,b in zip(refinement,refinement[1:])),refinement
    base=benchmark_case((0,90,90,0),'bending',16)
    base_path,base_result,base_u=execute(base)
    rotated=base.model_dump(mode='json')
    axis=np.array([1.,2.,3.]);axis/=np.linalg.norm(axis);angle=.63
    cross=np.array([[0,-axis[2],axis[1]],[axis[2],0,-axis[0]],[-axis[1],axis[0],0]])
    R=np.eye(3)*np.cos(angle)+(1-np.cos(angle))*np.outer(axis,axis)+np.sin(angle)*cross
    rotated.update(axis_x=(R@np.array(base.axis_x)).tolist(),axis_y=(R@np.array(base.axis_y)).tolist(),
        origin_m=[.2,-.1,.3],tip_force_n=(R@np.array(base.tip_force_n)).tolist())
    for p in rotated['plies']:
        p['axis_1']=(R@np.array(p['axis_1'])).tolist();p['axis_2']=(R@np.array(p['axis_2'])).tolist()
    rotation_path,rotation_result,rotation_u=execute(LayeredCompositeCase.model_validate(rotated))
    stress_a=np.asarray(base_result['ip_stress_local_pa']);stress_b=np.asarray(rotation_result['ip_stress_local_pa'])
    tensor_error=float(abs(stress_a-stress_b).max()/abs(stress_a).max())
    assert abs(rotation_u/base_u-1)<2e-5 and tensor_error<2e-4
    refined=benchmark_case((0,90,90,0),'bending',16,through=2);depth_path,depth_result,depth_u=execute(refined)
    assert abs(depth_u/base_u-1)<.002
    coupled=[]
    for load in ('membrane','bending'):
        case=benchmark_case((0,90),load,32);path,result,actual=execute(case)
        error=abs(actual/thin_reference(case,(0,90),load)-1);assert error<.005
        row=dict(stack=[0,90],load=load,native_run=path.name,relative_error=error)
        if load=='membrane':
            weights=layered_loads(case)[:,0]/case.tip_force_n[0]
            transverse=float(weights@np.asarray(result['displacement_m'])[:,2])
            expected=-case.tip_force_n[0]/case.width_m*thin_flexibility(case,(0,90))[3,0]*case.length_m**2/2
            coupling_error=abs(transverse/expected-1);assert coupling_error<.005
            row.update(coupled_transverse_displacement_m=transverse,thin_reference_transverse_m=expected,coupling_relative_error=coupling_error)
        coupled.append(row);print(f'unsymmetric 0/90 {load}: {error:.6g}',flush=True)
    report=dict(kind='layered_composite_native_benchmarks',schema_version='1.0',passed=True,
        reference='Thin CLT free-transverse-resultant cantilever beam: axial F L (ABD^-1)[0,0]/b; bending F L^3 (ABD^-1)[3,3]/(3b).',
        qualification='Finite-width clamped 3-D solids differ from the thin beam idealization; numerical residual tolerance remains 2e-4 for every run.',
        refinement=rows,rotation=dict(base_run=base_path.name,rotated_run=rotation_path.name,displacement_relative=abs(rotation_u/base_u-1),local_tensor_relative=tensor_error),
        through_thickness=dict(base_run=base_path.name,refined_run=depth_path.name,displacement_relative=abs(depth_u/base_u-1)),unsymmetric_coupling=coupled)
    (output/'layered-composite-benchmarks.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--calculix')
    args=parser.parse_args();validate(args.output,args.calculix)
