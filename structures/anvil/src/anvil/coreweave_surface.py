"""One constant-radius skin. Geometry comes from the retained zone vertices."""
import argparse
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt

from .models import Record
from .layered_composite_models import frame, Vector
from .composite_laminate_zones import _read
from .coreweave_mapping import coverage
from .coreweave_review import digest


class Sector(Record):
    version: Literal['coreweave-sector-1','coreweave-sector-2']
    zone: str
    center_m: Vector
    tangent: Vector
    generator: Vector
    radius_m: FiniteFloat = Field(gt=0,le=1e6)
    width_m: FiniteFloat = Field(gt=0,le=100)
    arc_m: FiniteFloat = Field(gt=0,le=100)
    seam_rad: FiniteFloat = Field(ge=-6.284,le=6.284)
    fiber_deg: FiniteFloat = Field(ge=-180,le=180)
    stack_normal: Literal['outward']
    nx: StrictInt = Field(ge=2,le=256)
    ny: StrictInt = Field(ge=1,le=16)
    tip_force_n: Vector
    tip_moment_nm: FiniteFloat


def axes(p, s):
    r = frame(p.tangent,p.generator)
    t = s/p.radius_m
    return r @ np.array([[np.cos(t),0,np.sin(t)],[0,1,0],[-np.sin(t),0,np.cos(t)]])


def position(p,s,y):
    return np.asarray(p.center_m)+axes(p,s)@[0,y,p.radius_m]


def surface(raw,setup):
    from oxcart_coreweave.curved_frame import transport
    p = Sector.model_validate(setup)
    project = _read(raw)
    schedule = project.layups[p.zone]
    if schedule['core'] or p.arc_m/p.radius_m>np.pi:
        raise ValueError('Use a solid laminate sector up to a half turn.')
    faces = [f for f in project.preview.faces if project.zones.get(f.id)==p.zone]
    transport(faces,list(p.tangent))
    r = frame(p.tangent,p.generator)
    triangles = []
    for f in faces:
        xyz = (np.asarray(f.points_mm)*.001-p.center_m) @ r
        if np.max(abs(np.hypot(xyz[:,0],xyz[:,2])-p.radius_m)) > 1e-8:
            raise ValueError('Zone is outside cylinder tolerance.')
        a = np.arctan2(xyz[:,0],xyz[:,2])
        # Unwrap about the physical mid-meridian. Changing the chart seam is a relabeling.
        middle = p.arc_m/(2*p.radius_m)
        a = middle+np.arctan2(np.sin(a-middle),np.cos(a-middle))
        uv = np.column_stack([a*p.radius_m,xyz[:,1]])
        for indices in f.triangles:
            tri = uv[list(indices)]
            if np.ptp(tri[:,0]) >= np.pi*p.radius_m/2:
                raise ValueError('Ambiguous seam or coarse chord.')
            triangles.append(tri)
    length,width = p.arc_m,p.width_m
    coverage(np.array(triangles),np.array([[[0,0],[length,0],[length,width],[0,width]]]))
    cells,chart,stations = [],[],[]
    ds,dy = length/p.nx,width/p.ny
    angle = np.deg2rad(p.fiber_deg)
    for i in range(p.nx):
        for j in range(p.ny):
            corners = [[(i+u)*ds,(j+v)*dy] for u,v in ((0,0),(1,0),(1,1),(0,1))]
            chart.append(corners)
            cells.append([position(p,*point).tolist() for point in corners])
            for q,xi in enumerate((-1/np.sqrt(3),1/np.sqrt(3))):
                s,y = (i+(1+xi)/2)*ds,(j+.5)*dy
                basis = axes(p,s)
                stations.append(dict(element=len(cells),station=q+1,s_m=s,
                    chart_angle_rad=s/p.radius_m-p.seam_rad,position_m=position(p,s,y).tolist(),
                    axes=basis.T.tolist(),fiber=(basis@[np.cos(angle),np.sin(angle),0]).tolist(),
                    weight_m2=ds*dy/2))
    return dict(chart_m=chart,corners_m=cells,stations=stations,setup=p.model_dump(mode='json'),
                geometry=project.geometry_revision,schedule=project.schedule_revision(p.zone),
                zone_id=project.identities[p.zone]['zone'],mesh=digest(cells))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('request',type=Path)
    parser.add_argument('--preview',type=Path)
    args = parser.parse_args()
    grid = surface(args.project.read_bytes(),json.loads(args.request.read_bytes())['setup'])
    if args.preview:
        from .coreweave_screen import publish
        rows = {str(s['element']):dict(s,zone_id=grid['zone_id'],utilization=None,
                    angle=grid['setup']['fiber_deg']) for s in grid['stations'][::2]}
        publish(dict(scope='Unrolled cylinder · zero-degree reference',geometry=grid['geometry'],
                     schedules={grid['zone_id']:grid['schedule']},elements=list(range(1,len(rows)+1)),
                     corners_m=grid['corners_m'],chart_m=grid['chart_m'],rows=rows),args.preview)
    print(json.dumps(grid,allow_nan=False))


if __name__=='__main__':
    main()
