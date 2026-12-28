"""Retain fresh native curved/joined shell references, refinements and rotations."""
import argparse
import json
from pathlib import Path
import tempfile
import numpy as np
from anvil.models import Material
from anvil.shell_models import ShellForce
from anvil.airframe_shell_models import airframe_shell_case, airframe_shell_loads
from anvil.airframe_shell_native import solve_airframe_shell, read_airframe_shell_run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--calculix',required=True); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); args.output.mkdir(parents=True,exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix='airframe-shell-acceptance-',dir=args.output)); records=[]; results={}
    configurations=[]
    for n in (2,4,8):
        configurations.append(('curved-axial-'+str(n),dict(configuration='curved_skin',nx=2,ny=n,radius_m=.2,width_m=.4,
            material=Material(young_modulus_pa=7e10,poisson_ratio=0.),tip_force_n=(1.,0,0))))
    for n in (4,8,16):
        configurations.append(('curved-pressure-'+str(n),dict(configuration='curved_skin',nx=n,ny=n,pressure_pa=1.,tip_force_n=(0,0,0))))
        configurations.append(('joined-t-'+str(n),dict(configuration='skin_spar',radius_m=0.,length_m=1.,width_m=.1,depth_m=.05,
            skin_thickness_m=.001,web_thickness_m=.001,nx=n,ny=4,nz=2,tip_force_n=(0,0,-.01))))
    for shape in ('skin_spar','skin_rib','skin_rib_spar'):
        configurations.append((shape,dict(configuration=shape)))
    configurations.append(('joined-axial',dict(configuration='skin_spar',radius_m=0.,width_m=.1,depth_m=.05,
        material=Material(young_modulus_pa=7e10,poisson_ratio=0.),tip_force_n=(2/3,0,0))))
    x=np.array([2.,3.,6.])/7; y=np.array([3.,-2.,0.])/np.sqrt(13)
    rotation=np.column_stack((x,y,np.cross(x,y)))
    configurations.extend([('rotated-'+shape,dict(configuration=shape,axis_x=x,axis_y=y,origin=(.12,-.07,.2),
        tip_force_n=rotation@np.array([0,0,-.1]))) for shape in ('skin_spar','skin_rib_spar')])
    # Different materials and thicknesses still join through actual common nodes.
    configurations.append(('mixed-patches',dict(configuration='skin_rib_spar',web_thickness_m=.0015,
        web_material=Material(name='Web alloy',young_modulus_pa=110e9,poisson_ratio=.28))))
    for name,options in configurations:
        case=airframe_shell_case(name=name,**options)
        if name=='joined-axial':
            # Complete a constant axial traction over both skin and spar end
            # sections. The shared seam receives contributions from both.
            web=next(p for p in case.patches if p.role=='spar')
            end=sorted({node for e in web.elements for node in case.quads[e] if abs(case.nodes[node][0]-.5)<1e-12},
                       key=lambda n:-case.nodes[n][2])
            nz=(len(end)-1)//2
            for j in range(nz):
                for k,w in ((0,1/6),(1,4/6),(2,1/6)):
                    case.forces.append(ShellForce(node=end[2*j+k],force_n=(w/(3*nz),0,0)))
        run=solve_airframe_shell(case,root,executable=args.calculix)
        loaded=read_airframe_shell_run(run); result=loaded['result']; results[name]=result
        u=np.asarray(result['displacement_m']); tip=np.isclose(np.asarray(case.nodes)[:,0],options.get('length_m',.5))
        record=dict(name=name,run=str(run),nodes=len(case.nodes),elements=len(case.quads),joints=len(case.joints),
            strain_energy_j=result['strain_energy_j'],checks=result['checks'])
        if name.startswith('curved-axial'):
            exact=1*.5/(7e10*.4*.002); observed=float(u[tip,0].mean())
            record.update(reference='Axial membrane PL/(E t arc_width), nu=0',reference_tip_m=exact,
                          computed_tip_m=observed,relative_error=abs(observed/exact-1))
        if name=='joined-axial':
            exact=.5/(7e10*.002*(.1+.05)); observed=float(u[tip,0].mean())
            record.update(reference='Joined T-section uniform axial traction PL/(E t (width+depth)), nu=0',
                          reference_tip_m=exact,computed_tip_m=observed,relative_error=abs(observed/exact-1))
        if name.startswith('joined-t'):
            # Thin-wall T section: both material strips include their own centroidal inertia.
            t,b,h,E,P,L=.001,.1,.05,7e10,-.01,1.
            zbar=-(t*h)*(h/2)/(t*(b+h))
            inertia=b*t**3/12+t*h**3/12+(b*t)*zbar**2+(h*t)*(-h/2-zbar)**2
            exact=P*L**3/(3*E*inertia)
            observed=float(np.sum(airframe_shell_loads(case)*u)/P)
            record.update(reference='Euler-Bernoulli thin-wall T-section; local plate/shear effects retained by FE',
                          reference_tip_m=exact,computed_tip_m=observed,relative_error=abs(observed/exact-1))
        if name.startswith('rotated-'):
            original=results[name.removeprefix('rotated-')]
            u0=np.asarray(original['displacement_m'])
            record['rotation_displacement_relative']=float(np.abs(u-u0@rotation.T).max()/np.abs(u0).max())
            record['rotation_energy_relative']=abs(result['strain_energy_j']/original['strain_energy_j']-1)
            s=np.asarray(original['ip_stress_pa']); target=s[:,:,[0,3,4,3,1,5,4,5,2]].reshape(*s.shape[:2],3,3)
            target=np.einsum('ia,eqab,jb->eqij',rotation,target,rotation)
            actual=np.asarray(result['ip_stress_pa'])[:,:,[0,3,4,3,1,5,4,5,2]].reshape(target.shape)
            record['rotation_stress_relative']=float(np.abs(actual-target).max()/np.abs(target).max())
        records.append(record); print(json.dumps(record),flush=True)
    keyed={r['name']:r for r in records}
    assert keyed['curved-axial-8']['relative_error']<2e-5
    assert keyed['joined-axial']['relative_error']<2e-5
    assert keyed['curved-axial-8']['relative_error']<keyed['curved-axial-4']['relative_error']<keyed['curved-axial-2']['relative_error']<.005
    for prefix in ('curved-pressure','joined-t'):
        values=[keyed[prefix+'-'+str(n)]['strain_energy_j'] for n in (4,8,16)]
        assert 0<values[2]-values[1]<values[1]-values[0]
        assert abs(values[2]/values[1]-1)<.03
    assert keyed['joined-t-16']['relative_error']<.08
    for record in records:
        for key,value in record.items():
            if key.startswith('rotation_'): assert value<2e-4,(record['name'],key,value)
    evidence=dict(passed=True,solver='CalculiX 2.23 / SPOOLES',records=records,
        scope='Software acceptance for conforming curved isotropic shells and rigid common-node joints. Reference/refinement tolerances are separate from 2e-4 physical replay gates; no aircraft or joint strength qualification.')
    (root/'acceptance.json').write_text(json.dumps(evidence,indent=2,allow_nan=False),encoding='utf-8')
    print(root)


if __name__=='__main__': main()
