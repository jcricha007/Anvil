"""Fresh CalculiX membrane, bending, pressure and rotated-panel acceptance."""
import argparse
import json
from pathlib import Path
import tempfile
import numpy as np
from anvil.shell_models import panel_case
from anvil.shell_native import solve_shell,read_shell_run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--calculix',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); args.output.mkdir(parents=True,exist_ok=True)
    root=Path(tempfile.mkdtemp(prefix='shell-acceptance-',dir=args.output))
    records=[]
    configurations=[('membrane',4,(100.,0,0),0.,0.),('bending-4',4,(0,0,-.1),0.,0.),
        ('bending-8',8,(0,0,-.1),0.,0.),('bending-16',16,(0,0,-.1),0.,0.),
        ('pressure',8,(0,0,0),1.,0.),('poisson',8,(0,0,-.1),0.,.3),('rotated-poisson',8,(-.1,0,0),0.,.3)]
    for name,nx,force,pressure,nu in configurations:
        rotated=name=='rotated-poisson'
        case=panel_case(length_m=.5,width_m=.1,thickness_m=.002,nx=nx,ny=2,
            material={'young_modulus_pa':7e10,'poisson_ratio':nu},tip_force_n=force,pressure_pa=pressure,
            origin=(1,2,3) if rotated else (0,0,0),axis_x=(0,1,0) if rotated else (1,0,0),
            axis_y=(0,0,1) if rotated else (0,1,0),role='spar' if rotated else 'skin')
        run=solve_shell(case,root,executable=args.calculix)
        loaded=read_shell_run(run); u=np.asarray(loaded['result']['displacement_m']); nodes=np.asarray(case.nodes)
        tip=np.isclose(nodes[:,1],2.5) if rotated else np.isclose(nodes[:,0],.5)
        observed=float(np.mean(u[tip,0 if name=='membrane' or rotated else 2]))
        exact=(100*.5/(7e10*.1*.002) if name=='membrane' else
               -.1*.5**4/(8*7e10*(.1*.002**3/12)) if pressure else -.1*.5**3/(3*7e10*(.1*.002**3/12)))
        record=dict(name=name,run=str(run),computed_tip_m=observed,checks=loaded['result']['checks'])
        if nu==0: record.update(reference_tip_m=exact,relative_error=abs(observed/exact-1))
        records.append(record); print(json.dumps(record),flush=True)
    assert records[0]['relative_error']<1e-5
    assert records[3]['relative_error']<records[2]['relative_error']<records[1]['relative_error']<.02
    assert records[4]['relative_error']<.02
    assert abs(records[6]['computed_tip_m']/records[5]['computed_tip_m']-1)<2e-4
    (root/'acceptance.json').write_text(json.dumps(dict(passed=True,records=records,
        scope='Planar isotropic linear shell software acceptance; no joined-airframe or composite-shell qualification.'),indent=2),encoding='utf-8')
    print(root)


if __name__=='__main__': main()
