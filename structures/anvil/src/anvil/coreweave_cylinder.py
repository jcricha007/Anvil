"""Cylindrical bending of a clamped laminate sector, constant along its generator."""
import argparse
import json
from pathlib import Path

import numpy as np

from .composite_laminates import laminate_stiffness
from .composite_laminate_archives import read_laminate_run
from .layered_composite_models import frame


def sector(request, radius_m, arc_m, width_m, force_n, moment_nm, panels,
           axis_x=(1,0,0), axis_y=(0,1,0)):
    """Integrate complementary energy on exact geometry, midpoint panels."""
    rotation = frame(axis_x, axis_y)
    force = np.asarray(force_n, float)
    if (type(panels) is not int or not 2 <= panels <= 4096 or force.shape != (3,)
            or not np.isfinite([radius_m,arc_m,width_m,moment_nm,*force,*rotation.flat]).all()
            or min(width_m,arc_m,radius_m) <= 0 or arc_m/radius_m > np.pi):
        raise ValueError('Use a finite positive sector up to 180 degrees and 2–4096 panels.')
    fx, fy, fz = force @ rotation
    if abs(fy) > 1e-10*max(np.linalg.norm(force),1e-12):
        raise ValueError('Generator force is unsupported.')
    load = np.array([fx,fz,moment_nm])
    a,b,d,z = laminate_stiffness(request)
    if min(arc_m,radius_m) < 20*(z[-1]-z[0]):
        raise ValueError('Use a thin sector with radius and length at least 20 thicknesses.')
    stiffness = width_m*np.array([[a[0,0], b[0,0]], [b[0,0], d[0,0]]])
    compliance = np.linalg.inv(stiffness)
    end = arc_m/radius_m
    theta = (np.arange(panels)+.5)*end/panels
    # cross(tip - section, force) projected on the positive generator.
    dx = 2*radius_m*np.sin((end-theta)/2)*np.cos((end+theta)/2)
    dz = -2*radius_m*np.sin((end-theta)/2)*np.sin((end+theta)/2)
    h = np.zeros((panels,2,3))
    h[:,0,0], h[:,0,1] = np.cos(theta), -np.sin(theta)
    h[:,1,0], h[:,1,1], h[:,1,2] = dz, -dx, 1
    resultants = h @ load
    strains = resultants @ compliance.T
    response = np.einsum('ijk,ij->k', h, strains)*arc_m/panels
    if (not np.isfinite(response).all() or np.linalg.norm(response[:2]) > .05*arc_m
            or abs(response[2]) > .05 or np.max(abs(strains[:,0])+z[-1]*abs(strains[:,1])) > .01):
        raise ValueError('Outside small-displacement benchmark range.')
    return dict(panels=panels, displacement_m=(rotation @ [response[0],0,response[1]]).tolist(),
                rotation_rad=float(response[2]), energy_j=float(load @ response/2),
                sample_angles_rad=theta.tolist(), axial_n_moment_nm=resultants.tolist(),
                membrane_strain_curvature_per_m=strains.tolist())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('section_run', type=Path)
    for key in ('radius-m','arc-m','width-m','moment-nm'):
        parser.add_argument('--'+key, type=float, required=True)
    parser.add_argument('--force-n', nargs=3, type=float, required=True)
    args = parser.parse_args()
    run = read_laminate_run(args.section_run)
    request = run['request']
    if not hasattr(request.origin, 'section'):
        parser.error('Select an imported Coreweave section archive.')
    section = request.origin.section
    runs = [sector(request, args.radius_m, args.arc_m, args.width_m, args.force_n, args.moment_nm,
                   n, section.x, section.y) for n in (16,64,256)]
    print(json.dumps(dict(scope='Experimental constrained cylinder using analyzed stack and explicit end loads',
                          request=run['result']['request_sha256'], runs=runs), allow_nan=False))


if __name__ == '__main__':
    main()
