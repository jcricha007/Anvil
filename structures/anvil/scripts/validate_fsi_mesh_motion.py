"""Native SU2_DEF component check; does NOT qualify the full preCICE pair."""
import argparse
import json
from pathlib import Path
import numpy as np


def reference_mesh():
    points=[(0,0,.1),(1,0,.1),(1,1,.1),(0,1,.1),(.5,.5,.1),(.5,.5,1.1)]
    cells=[(i,(i+1)%4,4,5) for i in range(4)]
    lines=['NDIME= 3','NELEM= 4']+['10 '+' '.join(map(str,c))+f' {i}' for i,c in enumerate(cells)]
    lines+=['NPOIN= 6']+[' '.join(map(str,p))+f' {i}' for i,p in enumerate(points)]
    lines+=['NMARK= 2','MARKER_TAG= interface','MARKER_ELEMS= 4']
    lines+=['5 '+f'{i} {(i+1)%4} 4' for i in range(4)]
    lines+=['MARKER_TAG= farfield','MARKER_ELEMS= 4']
    lines+=['5 '+f'{i} 5 {(i+1)%4}' for i in range(4)]
    return ('\n'.join(lines)+'\n').encode()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--su2-def',required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=args.output.resolve();root.mkdir(parents=True,exist_ok=False)
    from anvil.fsi_native import deform_surface
    from whisper.pressure_exchange import read_surface
    raw=reference_mesh();ids,x,tri=read_surface(raw,'interface')
    packet=dict(marker='interface');motion=np.zeros_like(x);motion[ids.index(4),2]=-.0001
    config='SOLVER= EULER\nMATH_PROBLEM= DIRECT\nMESH_FILENAME= mesh.su2\nMESH_FORMAT= SU2\nSYSTEM_MEASUREMENTS= SI\nMARKER_EULER= ( interface )\nMARKER_FAR= ( farfield )\n'
    first,a=deform_surface(raw,config,packet,motion,root/'motion-1',args.su2_def)
    second,b=deform_surface(raw,config,packet,2*motion,root/'motion-2',args.su2_def)
    replay,c=deform_surface(raw,config,packet,motion,root/'motion-replay',args.su2_def)
    passed=first==replay and first!=second
    report=dict(passed=passed,native_solver='SU2_DEF 8.5.0',first=a,second=b,replay=c,
                reference_restart_reproduced=first==replay,scope='mesh-motion component only; full native preCICE/CFD/FEA pair pending')
    (root/'acceptance.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    if not passed:raise RuntimeError('Reference-based mesh motion did not reproduce.')


if __name__=='__main__':main()
