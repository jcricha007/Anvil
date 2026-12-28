"""Exact pressure integration on a shared faceted CFD/C3D10 boundary.

This path requires identical triangular corner coordinates and straight
structural mid-edges. It never projects, searches or repairs the interface.
Linear CFD pressure is integrated against quadratic structural shape functions.
"""
import numpy as np
from .curved_transfer import surface, pressure_loads
from .solids import SolidCase, SolidForce, FACES, TRI_Q


OPTIONS = {'method': 'shared-quadratic'}


def shared_boundary(packet, mesh, region, *, checkpoint=lambda: None):
    """Verify exact source/solid boundary correspondence without assuming restraints."""
    checkpoint()
    if (packet.get('format'), packet.get('schema_version'), packet.get('units'), packet.get('normal_convention')) != (
            'whisper-pressure-surface', 1, 'SI', 'solid_outward'):
        raise ValueError('Unsupported pressure packet contract.')
    source = surface(packet['points_m'], packet['triangles'], checkpoint=checkpoint)
    if region not in mesh.face_regions: raise ValueError('Choose an existing exterior face region.')
    x = np.asarray(mesh.nodes); tetra = np.asarray(mesh.tetrahedra)
    faces = np.asarray([tetra[e, list(FACES[f-1])] for e, f in mesh.face_regions[region]])
    points = {tuple(p): i for i, p in enumerate(source['x'])}
    source_faces = {tuple(sorted(row)): i for i, row in enumerate(source['t'])}
    matched = []; corners = []; seen = set()
    for i, row in enumerate(faces):
        if i % 1024 == 0: checkpoint()
        ids = [points.get(tuple(x[n]), -1) for n in row[:3]]
        key = tuple(sorted(ids))
        if -1 in ids or key not in source_faces or key in seen:
            raise ValueError('Shared surface requires identical unique triangle corner coordinates.')
        seen.add(key); matched.append(source_faces[key]); corners.append(ids)
    if len(seen) != len(source_faces): raise ValueError('Shared surface has missing CFD or structural faces.')
    xyz = x[faces]; scale = max(float(np.ptp(source['x'], axis=0).max()), 1e-6)
    for mid, (a, b) in enumerate(((0,1), (1,2), (2,0)), 3):
        if np.max(np.linalg.norm(xyz[:, mid]-(xyz[:, a]+xyz[:, b])/2, axis=1)) > scale*1e-12:
            raise ValueError('Shared surface requires straight structural mid-edges.')
    cross = np.cross(xyz[:,1]-xyz[:,0], xyz[:,2]-xyz[:,0])
    if np.any(np.einsum('ij,ij->i', cross, source['normal'][matched]) <= 0):
        raise ValueError('Shared surface normals disagree.')
    checkpoint()
    return source, faces, corners, cross


def map_shared_pressure(packet, case, region, options, *, checkpoint=lambda: None):
    from .cfd_transfer import _digest
    if options != OPTIONS:
        raise ValueError('Shared-surface mapping accepts only method=shared-quadratic.')
    checkpoint(); case = SolidCase.model_validate(case.model_dump(mode='json'))
    if case.forces or case.surface_loads: raise ValueError('Choose an unloaded structural case.')
    source, faces, corners, cross = shared_boundary(packet, case.mesh, region, checkpoint=checkpoint)
    fluid = pressure_loads(packet, source, checkpoint=checkpoint)
    x = np.asarray(case.mesh.nodes)
    pressure = (np.asarray(packet['absolute_pressure_pa'])-packet['reference_pressure_pa'])[corners]
    forces = np.zeros_like(x); local = np.zeros((len(faces), 6, 3))
    for l, weight in TRI_Q:
        l = np.array(l); n = np.r_[l*(2*l-1), 4*l[0]*l[1], 4*l[1]*l[2], 4*l[2]*l[0]]
        local -= (pressure@l)[:, None, None]*n[None, :, None]*cross[:, None, :]*weight
    np.add.at(forces, faces.ravel(), local.reshape(-1, 3))
    sf = fluid.sum(axis=0); tf = forces.sum(axis=0)
    sm = np.cross(source['x'], fluid).sum(axis=0); tm = np.cross(x, forces).sum(axis=0)
    force_scale = max(float(np.linalg.norm(fluid, axis=1).sum()), 1e-12)
    moment_scale = force_scale*max(float(np.linalg.norm(source['x'], axis=1).max()), 1e-6)
    if np.linalg.norm(sf-tf) > force_scale*1e-9 or np.linalg.norm(sm-tm) > moment_scale*1e-9:
        raise ValueError('Shared pressure integration failed force/moment balance.')
    data = case.model_dump(mode='json')
    data['forces'] = [SolidForce(node=i, force_n=tuple(f)).model_dump(mode='json') for i,f in enumerate(forces) if np.any(f)]
    mapped = SolidCase.model_validate(data)
    area = float(source['area'].sum())
    audit = dict(format='anvil-one-way-pressure', schema_version=3, pressure_sha256=_digest(packet),
        source_case_sha256=_digest(case.model_dump(mode='json')), mapped_case_sha256=_digest(data),
        region=region, mapping_options=dict(OPTIONS), source_force_n=sf.tolist(), target_force_n=tf.tolist(),
        source_moment_nm=sm.tolist(), target_moment_nm=tm.tolist(), loaded_nodes=len(mapped.forces),
        source_area_m2=area, target_area_m2=area, relative_area_error=0., max_forward_distance_m=0.,
        max_reverse_distance_m=0., max_matched_normal_angle_deg=0., max_local_offset_fraction=0.,
        source_points=len(source['x']), source_triangles=len(source['t']), target_triangles=4*len(faces),
        coverage='every source triangle matches one exterior C3D10 face; identical corners and straight mid-edges',
        operator='linear CFD pressure integrated against quadratic C3D10 face shape functions',
        scope='one-way pressure on a shared faceted boundary; linear static C3D10')
    checkpoint(); return mapped, audit
