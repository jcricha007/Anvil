"""Build a bounded layered panel from an explicit saved Coreweave stack."""
import argparse
import json
from pathlib import Path

import numpy as np
from pydantic import FiniteFloat, StrictBool, StrictInt

from .composite_laminate_zones import zone_draft, _read
from .composite_laminates import ZoneSource
from .coreweave_mapping import coverage
from .layered_composite_models import LayeredCompositeCase, Vector
from .models import Record


class Setup(Record):
    representative: StrictBool
    length_m: FiniteFloat
    width_m: FiniteFloat
    nx: StrictInt
    ny: StrictInt
    through: StrictInt
    tip_force_n: Vector
    top_pressure_pa: FiniteFloat


def preflight(raw, zone, setup):
    setup = Setup.model_validate(setup)
    section = ZoneSource.model_validate(zone_draft(raw, zone)['origin']).section
    project = _read(raw)
    x, y = np.array(section.x), np.array(section.y)
    triangles = np.asarray([[f.points_mm[i] for i in tri] for f in project.preview.faces
                            if f.id in section.faces for tri in f.triangles])*1e-3
    ref = triangles[0, 0]
    uv = (triangles-ref) @ np.stack((x, y)).T
    corner = uv.min(axis=(0, 1))
    length, width = setup.length_m, setup.width_m
    if not setup.representative:
        # An explicitly reversed stack normal reverses the projected winding.
        a, b = uv[0,1:]-uv[0,0]
        if a[0]*b[1] < a[1]*b[0]:
            uv = uv[:, ::-1]
        coverage(uv-corner, np.array([[[0,0],[length,0],[length,width],[0,width]]]))
    cards, plies = {}, []
    for i, (p, saved) in enumerate(zip(section.plies, project.layups[zone]['plies'], strict=True)):
        m = saved['material']
        if 'e3_pa' not in m:
            raise ValueError(f'Ply {i+1} needs a sourced 3D material.')
        cards[p.material] = dict(name=m['id'], source=f"{m['source']} | revision {m['revision']}",
            E1=m['e1_pa'], E2=m['e2_pa'], E3=m['e3_pa'], G12=m['g12_pa'], G13=m['g13_pa'],
            G23=m['g23_pa'], nu12=m['nu12'], nu13=m['nu13'], nu23=m['nu23'])
        theta = np.deg2rad(p.angle_deg)
        c, s = np.cos(theta), np.sin(theta)
        plies.append(dict(material_id=p.material, thickness_m=p.thickness_m, axis_1=c*x+s*y,
                          axis_2=c*y-s*x, through_elements=setup.through))
    case = LayeredCompositeCase(name=zone, materials=cards, plies=plies, axis_x=x, axis_y=y,
        origin_m=ref+corner[0]*x+corner[1]*y, **setup.model_dump(exclude={'through','representative'}))
    return case, section


def estimate(case, section, setup):
    count = case.nx*case.ny*setup.through
    return dict(transfer='representative' if setup.representative else 'direct',
                clamp='x=0', traction='global tip force distributed over x=L',
                pressure='positive toward -z on top', elements=count*len(case.plies),
                ownership=[dict(ply_id=p.ply_id, first=i*count+1, last=(i+1)*count)
                           for i, p in enumerate(section.plies)], case=case.model_dump(mode='json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('zone')
    parser.add_argument('setup', type=Path)
    parser.add_argument('--solve', type=Path, metavar='OUTPUT')
    parser.add_argument('--calculix')
    args = parser.parse_args()
    setup = Setup.model_validate_json(args.setup.read_bytes())
    raw = args.project.read_bytes()
    case, section = preflight(raw, args.zone, setup)
    print(json.dumps(estimate(case, section, setup), indent=2))
    if args.solve:
        from .coreweave_coupon_native import solve
        print(solve(raw, args.zone, setup, args.solve, args.calculix))


if __name__ == '__main__':
    main()
