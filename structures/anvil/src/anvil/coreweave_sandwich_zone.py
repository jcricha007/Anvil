"""Sourced, perfectly bonded rectangular sandwich panel input contract."""
import argparse
import json
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt

from .models import Record
from .coreweave_panel import grid, Vector
from .coreweave_mapping import coverage
from .composite_laminate_zones import _read
from .composite_laminates import PlyMaterial, ply_stiffness, strain_transform
from .coreweave_review import digest


class Sandwich(Record):
    version: Literal['coreweave-sandwich-1']
    zone: str
    origin_m: Vector
    axis_x: Vector
    axis_y: Vector
    length_m: FiniteFloat = Field(gt=0,le=100)
    width_m: FiniteFloat = Field(gt=0,le=100)
    nx: StrictInt = Field(ge=4,le=80,multiple_of=2)
    ny: StrictInt = Field(ge=1,le=30)
    force_n: FiniteFloat = Field(gt=0,le=1e6)
    ribbon_deg: FiniteFloat = Field(ge=-180,le=180)
    interface: Literal['perfect']
    platen_pa: FiniteFloat | None = Field(default=None,gt=0)
    mode: Literal['plate','free-moment-strip']


def prepare(raw,setup):
    from oxcart_coreweave.zone_layup import core_material
    p = Sandwich.model_validate(setup)
    project = _read(raw)
    name = p.zone
    stack = project.layups[name]
    core,plies = stack['core'],stack['plies']
    if not core or 'card_utf8' not in core or not 0<core['after_ply']<len(plies):
        raise ValueError('Require a pinned core between two facesheets.')
    if p.nx*p.ny*8*len(plies)>250000:
        raise ValueError('Reduce the mesh to at most 250000 retained face samples.')
    if name not in project.frames:
        raise ValueError('Save a planar frame.')
    nodes,cells,xy = grid(p)
    axes = np.array([project.frames[name][k] for k in 'xyz'])
    if not np.allclose(axes[:2],[p.axis_x,p.axis_y],rtol=0,atol=1e-9):
        raise ValueError('Panel and zone frames differ.')
    points = np.asarray([[face.points_mm[i] for i in tri] for face in project.preview.faces
                         if project.zones.get(face.id)==name for tri in face.triangles])*.001-p.origin_m
    if np.max(abs(points@axes[2]))>1e-8:
        raise ValueError('Offset sandwich geometry.')
    uv = points@axes[:2].T
    from .coreweave_mapping import _area
    coverage(uv if _area(uv[0])>0 else uv[:,::-1],xy[cells])
    card = core_material(core)
    props = card['properties']
    if not {'shear_modulus_lt_mpa','shear_modulus_wt_mpa'} <= props.keys():
        raise ValueError('Both directional shear moduli are required.')
    c = core['thickness_mm']*.001
    modulus = props.get('compression_modulus_t_mpa')
    if p.platen_pa and (not modulus or p.platen_pa>modulus*1e4):
        raise ValueError('Platen test needs compression data within 1% strain.')
    g = np.array([props['shear_modulus_lt_mpa'],props['shear_modulus_wt_mpa']])*1e6
    a = np.deg2rad(p.ribbon_deg)
    rot = np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]])
    shear = rot@np.diag(g)@rot.T*c
    ids = project.identities[name]
    total = c + sum(ply['thickness_mm']*.001 for ply in plies)
    if p.length_m<10*total:
        raise ValueError('Use a span of at least ten thicknesses.')
    z = -total/2
    abd = np.zeros((6,6))
    layers = []
    mass = card['density_kg_m3']*c
    for i,ply in enumerate(plies):
        if i==core['after_ply']:
            z += c
        m = ply['material']
        if 'e1_pa' not in m:
            raise ValueError('Both skins require sourced elastic properties.')
        material = PlyMaterial(name=m['id'],source=m['source'],density_kg_m3=m['density_kg_m3'],
                               **{k:m[k] for k in ('e1_pa','e2_pa','g12_pa','nu12')})
        q = ply_stiffness(material)
        t = strain_transform(ply['angle_deg'])
        thickness = ply['thickness_mm']*.001
        upper = z+thickness
        mid = (upper+z)/2
        moment = np.array([[1,mid],[mid,mid*mid+thickness**2/12]])
        abd += np.kron(moment,t.T@q@t)*thickness
        layers.append(dict(ply_id=ids['plies'][i],side='bottom' if i<core['after_ply'] else 'top',
                           material=m,bounds_m=[z,upper],local=(q@t).tolist()))
        mass += m['density_kg_m3']*thickness
        z = upper
    return dict(core_id=digest([ids['zone'],'core']),core_digest=core['card_sha256'],
                core_revision=card['revision'],ribbon_deg=p.ribbon_deg,thickness_m=c,interface=p.interface,
                layers=layers,geometry=project.geometry_revision,schedule=project.schedule_revision(name),
                zone_id=ids['zone'],abd=abd.tolist(),shear_n_m=shear.tolist(),mass_kg=mass*p.length_m*p.width_m,
                platen_shortening_m=p.platen_pa*c/(modulus*1e6) if p.platen_pa else None,
                compression_available=bool(modulus),strength='unassessed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project',type=Path)
    parser.add_argument('request',type=Path)
    a = parser.parse_args()
    print(json.dumps(prepare(a.project.read_bytes(),json.loads(a.request.read_bytes())['setup']),indent=2))


if __name__=='__main__':
    main()
