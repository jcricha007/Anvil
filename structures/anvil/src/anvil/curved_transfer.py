"""Bounded, conservative pressure transfer between nonmatching faceted surfaces.

The structural skin is the four-triangle tessellation of each C3D10 face,
including its actual mid-edge nodes. Projection is explicit and audited in
both directions. A local force couple preserves moments across accepted small
offsets. This is a one-way surface approximation, not the preCICE operator.
"""
from __future__ import annotations

import heapq
import numpy as np
from pydantic import Field, FiniteFloat

from .models import Record
from .solids import FACES, SolidCase, SolidForce


class SurfaceTransferOptions(Record):
    max_distance_m: FiniteFloat = Field(gt=0, le=.05)
    max_normal_angle_deg: FiniteFloat = Field(default=30, gt=0, le=60)
    max_relative_area_error: FiniteFloat = Field(default=.03, gt=0, le=.1)
    max_local_offset_fraction: FiniteFloat = Field(default=.2, gt=0, le=.5)


def surface(points, triangles, *, checkpoint=lambda: None):
    checkpoint()
    x, t = np.asarray(points, float), np.asarray(triangles)
    if (x.ndim != 2 or x.shape[1] != 3 or not 3 <= len(x) <= 200000
            or not np.isfinite(x).all() or t.ndim != 2 or t.shape[1] != 3
            or not 1 <= len(t) <= 400000 or t.dtype.kind not in 'iu'
            or t.min() < 0 or t.max() >= len(x)):
        raise ValueError('Invalid or oversized triangulated interface.')
    if len(np.unique(t)) != len(x) or len(np.unique(x, axis=0)) != len(x):
        raise ValueError('Surface points must be unique and all used.')
    if len({tuple(sorted(row)) for row in t}) != len(t):
        raise ValueError('Duplicate surface triangle.')
    xyz = x[t]
    cross = np.cross(xyz[:, 1]-xyz[:, 0], xyz[:, 2]-xyz[:, 0])
    twice_area = np.linalg.norm(cross, axis=1)
    if np.any(twice_area <= 1e-14):
        raise ValueError('Degenerate surface triangle.')
    normal = cross/twice_area[:, None]
    edges, adjacent = {}, [[] for _ in x]
    neighbours = [set() for _ in t]
    for i, row in enumerate(t):
        if i % 256 == 0:
            checkpoint()
        for n in row:
            adjacent[n].append(i)
        for a, b in zip(row, np.roll(row, -1)):
            edges.setdefault(tuple(sorted((a, b))), []).append((a, b, i))
    boundary = []
    for i, entries in enumerate(edges.values()):
        if i % 256 == 0:
            checkpoint()
        if len(entries) > 2:
            raise ValueError('Non-manifold surface edge.')
        if len(entries) == 2:
            a, b = entries
            if a[:2] != b[:2][::-1]:
                raise ValueError('Inconsistent surface orientation.')
            neighbours[a[2]].add(b[2]); neighbours[b[2]].add(a[2])
        else:
            boundary.append(entries[0][:2])
    seen, todo = {0}, [0]
    visited = 0
    while todo:
        if visited % 256 == 0:
            checkpoint()
        visited += 1
        for j in neighbours[todo.pop()]-seen:
            seen.add(j); todo.append(j)
    if len(seen) != len(t):
        raise ValueError('Choose one connected surface interface.')
    following = dict(boundary)
    if len(following) != len(boundary) or len({b for a, b in boundary}) != len(boundary):
        raise ValueError('Non-manifold surface boundary.')
    unseen, loops = set(following), 0
    visited = 0
    while unseen:
        start = next(iter(unseen)); node = start; loops += 1
        while node in unseen:
            if visited % 256 == 0:
                checkpoint()
            visited += 1
            unseen.remove(node)
            if node not in following:
                raise ValueError('Open boundary chain.')
            node = following[node]
        if node != start:
            raise ValueError('Invalid boundary loop.')
    checkpoint()
    return dict(x=x, t=t, xyz=xyz, normal=normal, area=twice_area/2,
                adjacent=adjacent, boundary_loops=loops)


def structural_surface(mesh, region, *, checkpoint=lambda: None):
    checkpoint()
    if region not in mesh.face_regions:
        raise ValueError('Choose an existing exterior face region.')
    triangles = []
    for i, (e, f) in enumerate(mesh.face_regions[region]):
        if i % 256 == 0:
            checkpoint()
        ids = [mesh.tetrahedra[e][i] for i in FACES[f-1]]
        triangles.extend([[ids[i] for i in row] for row in
                          ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))])
    ids = np.unique(triangles)
    local = np.full(len(mesh.nodes), -1, dtype=int); local[ids] = np.arange(len(ids))
    checkpoint()
    result = surface(np.asarray(mesh.nodes)[ids], local[np.asarray(triangles)], checkpoint=checkpoint)
    result['node_ids'] = ids
    return result


def _closest(point, xyz):
    """Exact closest point on each triangle, including its edges."""
    a = xyz[:, 0]; u = xyz[:, 1]-a; v = xyz[:, 2]-a; w = point-a
    uu = np.einsum('ij,ij->i', u, u); vv = np.einsum('ij,ij->i', v, v)
    uv = np.einsum('ij,ij->i', u, v)
    wu = np.einsum('ij,ij->i', w, u); wv = np.einsum('ij,ij->i', w, v)
    den = uu*vv-uv*uv
    s = (wu*vv-wv*uv)/den; q = (wv*uu-wu*uv)/den
    bary = np.column_stack((1-s-q, s, q))
    projected = np.einsum('ij,ijk->ik', bary, xyz)
    d2 = np.sum((projected-point)**2, axis=1)
    d2[np.any(bary < 0, axis=1)] = np.inf
    for i, j in ((0, 1), (1, 2), (2, 0)):
        edge = xyz[:, j]-xyz[:, i]
        fraction = np.clip(np.einsum('ij,ij->i', point-xyz[:, i], edge)/
                           np.einsum('ij,ij->i', edge, edge), 0, 1)
        candidate = xyz[:, i]+fraction[:, None]*edge
        distance = np.sum((candidate-point)**2, axis=1)
        replace = distance < d2
        d2[replace] = distance[replace]
        bary[replace] = 0
        bary[replace, i] = 1-fraction[replace]; bary[replace, j] = fraction[replace]
    return d2, bary


class SurfaceIndex:
    """AABB tree: bounded-memory exact nearest compatible facet search."""
    def __init__(self, skin, *, checkpoint=lambda: None):
        checkpoint()
        self.skin = skin; self.nodes = []; self.evaluated = 0
        xyz = skin['xyz']; centers = xyz.mean(axis=1)
        def build(ids):
            checkpoint()
            index = len(self.nodes); self.nodes.append(None)
            lower = xyz[ids].min(axis=(0, 1)); upper = xyz[ids].max(axis=(0, 1))
            if len(ids) <= 12:
                self.nodes[index] = (lower, upper, ids, None)
            else:
                axis = np.argmax(np.ptp(centers[ids], axis=0))
                order = ids[np.argsort(centers[ids, axis], kind='stable')]
                checkpoint()
                half = len(order)//2
                children = (build(order[:half]), build(order[half:]))
                self.nodes[index] = (lower, upper, None, children)
            return index
        build(np.arange(len(xyz)))
        checkpoint()

    def nearest(self, point, normals, options, *, checkpoint=lambda: None):
        checkpoint()
        limit = options.max_distance_m**2
        cosine = np.cos(np.deg2rad(options.max_normal_angle_deg))
        found = None; queue = [(0., 0)]; visited = 0
        while queue:
            if visited % 64 == 0:
                checkpoint()
            visited += 1
            bound, index = heapq.heappop(queue)
            if bound > limit:
                break
            lower, upper, ids, children = self.nodes[index]
            if ids is None:
                for child in children:
                    lo, hi, _, _ = self.nodes[child]
                    delta = np.maximum(np.maximum(lo-point, point-hi), 0)
                    distance = float(delta@delta)
                    if distance <= limit:
                        heapq.heappush(queue, (distance, child))
            else:
                self.evaluated += len(ids)
                if self.evaluated > 100_000_000:
                    raise ValueError('Surface search work budget exceeded; refine the selected regions.')
                compatible = np.max(self.skin['normal'][ids]@normals.T, axis=1) >= cosine
                ids = ids[compatible]
                if not len(ids):
                    continue
                distances, bary = _closest(point, self.skin['xyz'][ids])
                xyz = self.skin['xyz'][ids]
                shortest = np.linalg.norm(xyz-np.roll(xyz, 1, axis=1), axis=2).min(axis=1)
                distances[distances > (options.max_local_offset_fraction*shortest)**2] = np.inf
                k = int(np.argmin(distances))
                if distances[k] <= limit:
                    limit = float(distances[k]); found = (int(ids[k]), bary[k], np.sqrt(limit))
        if found is None:
            checkpoint()
            distances, _ = _closest(point, self.skin['xyz'])
            nearest = int(np.argmin(distances))
            angle = float(np.rad2deg(np.arccos(np.clip(np.max(self.skin['normal'][nearest]@normals.T), -1, 1))))
            raise ValueError(f'Uncovered or oppositely oriented surface: distance/normal/local facet-size tolerance exceeded at {point.tolist()}; nearest facet distance {np.sqrt(distances[nearest]):g} m, normal angle {angle:g} deg.')
        return found


def _skew(x):
    a, b, c = x
    return np.array([[0., -c, b], [c, 0., -a], [-b, a, 0.]])


def local_force_map(point, xyz, bary):
    """9x3 map; transpose reproduces rigid translations and rotations at point.

Minimize the force correction to barycentric distribution subject to exact
resultant force and moment. Normalize lengths before the six-constraint solve.
    """
    origin = xyz.mean(axis=0)
    scale = float(np.max(np.linalg.norm(xyz-origin, axis=1)))
    y = (xyz-origin)/scale; p = (point-origin)/scale
    constraint = np.vstack((np.tile(np.eye(3), (1, 3)), np.hstack([_skew(v) for v in y])))
    desired = np.vstack((np.eye(3), _skew(p)))
    initial = np.vstack([weight*np.eye(3) for weight in bary])
    correction = np.linalg.lstsq(constraint, desired-constraint@initial, rcond=1e-12)[0]
    result = initial+correction
    if not np.allclose(constraint@result, desired, atol=1e-10, rtol=0):
        raise ValueError('Ill-conditioned local surface force map.')
    if sum(np.linalg.norm(block, 2) for block in result.reshape(3, 3, 3)) > 4:
        raise ValueError('Local force-couple amplification exceeds four; refine the interface.')
    return result


def pressure_loads(packet, skin=None, *, checkpoint=lambda: None):
    skin = skin or surface(packet['points_m'], packet['triangles'], checkpoint=checkpoint)
    reference = packet['reference_pressure_pa']
    p = np.asarray(packet['absolute_pressure_pa'], float)
    if not np.isfinite(reference) or reference < 0 or p.shape != (len(skin['x']),) or not np.isfinite(p).all() or np.any(p <= 0):
        raise ValueError('Finite positive absolute pressures and nonnegative reference pressure required.')
    p = p-reference
    t = skin['t']; force = np.zeros_like(skin['x'])
    local = -(p[t]+p[t].sum(axis=1)[:, None])[:, :, None]*skin['normal'][:, None, :]*skin['area'][:, None, None]/12
    np.add.at(force, t.ravel(), local.reshape(-1, 3))
    return force


def map_curved_pressure(packet, case, region, options, *, checkpoint=lambda: None):
    from .cfd_transfer import _digest
    checkpoint()
    options = SurfaceTransferOptions.model_validate(options)
    case = SolidCase.model_validate(case.model_dump(mode='json'))
    if case.forces or case.surface_loads:
        raise ValueError('Choose an unloaded structural case.')
    if (packet.get('format') != 'whisper-pressure-surface' or packet.get('schema_version') != 1
            or packet.get('units') != 'SI' or packet.get('normal_convention') != 'solid_outward'):
        raise ValueError('Unsupported pressure packet contract.')
    source = surface(packet['points_m'], packet['triangles'], checkpoint=checkpoint)
    target = structural_surface(case.mesh, region, checkpoint=checkpoint)
    if source['boundary_loops'] != target['boundary_loops']:
        raise ValueError('Source and target boundary topology differs; missing patches or holes.')
    source_area = float(source['area'].sum()); target_area = float(target['area'].sum())
    area_error = abs(target_area-source_area)/source_area
    if area_error > options.max_relative_area_error:
        raise ValueError('Surface area/coverage tolerance exceeded.')
    fluid = pressure_loads(packet, source, checkpoint=checkpoint); forces = np.zeros((len(case.mesh.nodes), 3))
    target_index = SurfaceIndex(target, checkpoint=checkpoint)
    source_index = SurfaceIndex(source, checkpoint=checkpoint)
    maximum = [0., 0.]; max_fraction = 0.; maximum_angle = 0.
    # Forward nodes carry consistent pressure loads. Check facet centroids too;
    # reverse nodes and centroids detect omitted structural surface areas.
    for direction, (skin, index) in enumerate(((source, target_index), (target, source_index))):
        for i, point in enumerate(skin['x']):
            if i % 64 == 0:
                checkpoint()
            normals = skin['normal'][skin['adjacent'][i]]
            j, bary, distance = index.nearest(point, normals, options, checkpoint=checkpoint)
            cosine = float(np.max(index.skin['normal'][j]@normals.T))
            maximum_angle = max(maximum_angle, float(np.rad2deg(np.arccos(np.clip(cosine, -1, 1)))))
            maximum[direction] = max(maximum[direction], distance)
            xyz = index.skin['xyz'][j]
            local_size = np.min(np.linalg.norm(xyz-np.roll(xyz, 1, axis=0), axis=1))
            fraction = distance/local_size
            max_fraction = max(max_fraction, fraction)
            if fraction > options.max_local_offset_fraction:
                raise ValueError(f'Projection offset exceeds the local facet-size tolerance: direction {direction}, node {i}, position {point.tolist()}, distance {distance:g} m, shortest edge {local_size:g} m, fraction {fraction:g}.')
            if direction == 0:
                weights = local_force_map(point, xyz, bary)
                ids = target['node_ids'][target['t'][j]]
                np.add.at(forces, ids, (weights@fluid[i]).reshape(3, 3))
        for i, point in enumerate(skin['xyz'].mean(axis=1)):
            if i % 64 == 0:
                checkpoint()
            j, _, distance = index.nearest(point, skin['normal'][i:i+1], options, checkpoint=checkpoint)
            maximum[direction] = max(maximum[direction], distance)
            cosine = float(index.skin['normal'][j]@skin['normal'][i])
            maximum_angle = max(maximum_angle, float(np.rad2deg(np.arccos(np.clip(cosine, -1, 1)))))
            xyz = index.skin['xyz'][j]
            fraction = distance/np.min(np.linalg.norm(xyz-np.roll(xyz, 1, axis=0), axis=1))
            max_fraction = max(max_fraction, fraction)
            if fraction > options.max_local_offset_fraction:
                raise ValueError(f'Projection offset exceeds the local facet-size tolerance: direction {direction}, facet {i}, position {point.tolist()}, distance {distance:g} m, fraction {fraction:g}.')
    x = source['x']; y = np.asarray(case.mesh.nodes)
    sf = fluid.sum(axis=0); tf = forces.sum(axis=0)
    sm = np.cross(x, fluid).sum(axis=0); tm = np.cross(y, forces).sum(axis=0)
    force_scale = max(float(np.linalg.norm(fluid, axis=1).sum()), 1e-12)
    moment_scale = force_scale*max(float(np.linalg.norm(x, axis=1).max()), 1e-6)
    if np.linalg.norm(sf-tf) > force_scale*1e-9 or np.linalg.norm(sm-tm) > moment_scale*1e-9:
        raise ValueError('Conservative curved transfer failed force or moment balance.')
    data = case.model_dump(mode='json')
    data['forces'] = [SolidForce(node=i, force_n=tuple(f)).model_dump(mode='json') for i, f in enumerate(forces) if np.any(f)]
    mapped = SolidCase.model_validate(data)
    audit = dict(format='anvil-one-way-pressure', schema_version=2,
                 pressure_sha256=_digest(packet), source_case_sha256=_digest(case.model_dump(mode='json')),
                 mapped_case_sha256=_digest(data), region=region, mapping_options=options.model_dump(mode='json'),
                 source_force_n=sf.tolist(), target_force_n=tf.tolist(), source_moment_nm=sm.tolist(), target_moment_nm=tm.tolist(),
                 loaded_nodes=len(mapped.forces), source_area_m2=source_area, target_area_m2=target_area,
                 relative_area_error=area_error, max_forward_distance_m=maximum[0], max_reverse_distance_m=maximum[1],
                 max_matched_normal_angle_deg=maximum_angle,
                 max_local_offset_fraction=max_fraction, source_points=len(x), source_triangles=len(source['t']),
                 target_triangles=len(target['t']), search_facet_evaluations=target_index.evaluated+source_index.evaluated,
                 coverage='all vertices and facet centroids in both directions; bounded faceted approximation',
                 operator='facet barycentric forces plus minimum-norm local force couple',
                 scope='one-way pressure on nonmatching faceted curved surfaces; linear static C3D10')
    checkpoint()
    return mapped, audit
