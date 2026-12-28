"""Independent balance, rigid-motion and rejection checks for curved transfer."""
import copy
from types import SimpleNamespace
import numpy as np
import pytest

from anvil.curved_transfer import (SurfaceTransferOptions, structural_surface,
    map_curved_pressure, local_force_map, pressure_loads, surface, SurfaceIndex, _closest)
from anvil.solids import SolidMesh, SolidCase, SolidSupport, EDGES


def curved_case(curve=.025):
    corners = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [0., 0, 1]])
    center = corners.mean(axis=0)
    mids = np.array([(corners[a]+corners[b])/2 for a, b in EDGES])
    mids += curve*(mids-center)
    mesh = SolidMesh(nodes=np.vstack((corners, mids)).tolist(), tetrahedra=[tuple(range(10))],
                     face_regions={'skin': [(0, f) for f in range(1, 5)]})
    case = SolidCase(mesh=mesh, supports=[SolidSupport(node=i) for i in (0, 1, 2)])
    skin = structural_surface(mesh, 'skin')
    packet = dict(format='whisper-pressure-surface', schema_version=1, units='SI',
                  normal_convention='solid_outward', points_m=skin['x'].tolist(),
                  triangles=skin['t'].tolist(), absolute_pressure_pa=(101000+200*skin['x'][:, 0]).tolist(),
                  reference_pressure_pa=100000.)
    return packet, case


def refine(packet):
    packet = copy.deepcopy(packet); x = packet['points_m']; cache = {}; triangles = []
    for a, b, c in packet['triangles']:
        mid = []
        for i, j in ((a, b), (b, c), (c, a)):
            key = tuple(sorted((i, j)))
            if key not in cache:
                cache[key] = len(x); x.append(((np.array(x[i])+x[j])/2).tolist())
            mid.append(cache[key])
        ab, bc, ca = mid
        triangles.extend([[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]])
    packet['triangles'] = triangles
    packet['absolute_pressure_pa'] = (101000+200*np.array(x)[:, 0]).tolist()
    return packet


@pytest.mark.parametrize('curve', [0, .025])
def test_nonmatching_closed_curved_surface_conserves_force_moment(curve):
    packet, case = curved_case(curve); packet = refine(packet)
    original = case.model_dump(mode='json')
    mapped, audit = map_curved_pressure(packet, case, 'skin', {'max_distance_m': 1e-6})
    np.testing.assert_allclose(audit['source_force_n'], audit['target_force_n'], atol=1e-10)
    np.testing.assert_allclose(audit['source_moment_nm'], audit['target_moment_nm'], atol=1e-10)
    assert mapped.forces and original == case.model_dump(mode='json')
    xyz = np.array(packet['points_m'])[packet['triangles']]
    volume = np.einsum('ij,ij->i', xyz[:, 0], np.cross(xyz[:, 1], xyz[:, 2])).sum()/6
    np.testing.assert_allclose(audit['source_force_n'], [-200*volume, 0, 0], atol=1e-10)
    assert audit['max_forward_distance_m'] < 1e-12


def test_offset_map_reproduces_rigid_motion_and_virtual_work():
    xyz = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0]])
    bary = np.array([.2, .3, .5]); point = bary@xyz+[0, 0, .001]
    weights = local_force_map(point, xyz, bary)
    omega = np.array([.1, .2, .3]); translation = np.array([2., 3, 4])
    rigid = translation+np.cross(omega, xyz)
    np.testing.assert_allclose(weights.T@rigid.ravel(), translation+np.cross(omega, point), atol=1e-14)
    rng = np.random.default_rng(42); u = rng.normal(size=9); f = rng.normal(size=3)
    assert (weights.T@u)@f == pytest.approx(u@(weights@f), abs=1e-14)


def test_small_offset_conserves_moments_without_hiding_offset():
    packet, case = curved_case()
    packet['points_m'] = (np.array(packet['points_m'])+[0, 0, .001]).tolist()
    _, audit = map_curved_pressure(packet, case, 'skin', {'max_distance_m': .003})
    assert audit['max_forward_distance_m'] >= .000999
    np.testing.assert_allclose(audit['source_moment_nm'], audit['target_moment_nm'], atol=1e-10)


@pytest.mark.parametrize('kind', ['offset', 'normal', 'hole', 'duplicate', 'nan', 'negative_pressure', 'missing'])
def test_unusable_interfaces_fail(kind):
    packet, case = curved_case(); region = 'skin'
    if kind == 'offset': packet['points_m'] = (np.array(packet['points_m'])+.1).tolist()
    if kind == 'normal': packet['triangles'] = [t[::-1] for t in packet['triangles']]
    if kind == 'hole': packet['triangles'].pop()
    if kind == 'duplicate': packet['triangles'].append(packet['triangles'][0])
    if kind == 'nan': packet['points_m'][0][0] = float('nan')
    if kind == 'negative_pressure': packet['absolute_pressure_pa'][0] = -1
    if kind == 'missing': region = 'absent'
    with pytest.raises(ValueError):
        map_curved_pressure(packet, case, region, {'max_distance_m': .001})


def test_bvh_matches_brute_force_and_cancels():
    packet, case = curved_case(); packet = refine(refine(packet))
    skin = surface(packet['points_m'], packet['triangles']); index = SurfaceIndex(skin)
    opts = SurfaceTransferOptions(max_distance_m=.05, max_normal_angle_deg=60)
    rng = np.random.default_rng(55)
    for i in rng.choice(len(skin['t']), 30):
        normal = skin['normal'][i:i+1]; point = skin['xyz'][i].mean(axis=0)+normal[0]*.001
        _, _, distance = index.nearest(point, normal, opts)
        ids = np.flatnonzero((skin['normal']@normal.T).ravel() >= .5)
        d2, _ = _closest(point, skin['xyz'][ids])
        assert distance == pytest.approx(np.sqrt(d2.min()), abs=1e-12)
    calls = []
    def cancel():
        calls.append(1)
        if len(calls) > 2: raise InterruptedError('cancel')
    with pytest.raises(InterruptedError):
        map_curved_pressure(packet, case, 'skin', opts, checkpoint=cancel)


def test_preprocessing_and_search_have_bounded_checkpoints():
    packet, case = curved_case(); packet = refine(refine(refine(packet)))

    def cancel_at(target):
        calls = []
        def checkpoint():
            calls.append(1)
            if len(calls) == target:
                raise InterruptedError('cancel')
        return checkpoint

    # The third surface checkpoint is reached after the first 256 topology rows.
    with pytest.raises(InterruptedError):
        surface(packet['points_m'], packet['triangles'], checkpoint=cancel_at(3))

    # Structural face expansion has its own bounded checkpoint before topology.
    repeated = SimpleNamespace(nodes=case.mesh.nodes, tetrahedra=case.mesh.tetrahedra,
                               face_regions={'skin': [(0, 1)]*300})
    with pytest.raises(InterruptedError):
        structural_surface(repeated, 'skin', checkpoint=cancel_at(3))

    skin = surface(packet['points_m'], packet['triangles'])
    with pytest.raises(InterruptedError):
        SurfaceIndex(skin, checkpoint=cancel_at(3))

    # Identical overlapping bounds force the heap to traverse well beyond its
    # entry checkpoint before an exact zero-distance result can drain the queue.
    triangle = np.array([[0., 0, 0], [1., 0, 0], [0., 1., 0]])
    overlapping = dict(xyz=np.repeat(triangle[None, :, :], 1024, axis=0),
                       normal=np.repeat([[0., 0, 1.]], 1024, axis=0))
    index = SurfaceIndex(overlapping)
    opts = SurfaceTransferOptions(max_distance_m=.05, max_normal_angle_deg=60)
    calls = []
    def cancel_search():
        calls.append(index.evaluated)
        if len(calls) == 3:
            raise InterruptedError('cancel')
    with pytest.raises(InterruptedError):
        index.nearest(triangle.mean(axis=0), overlapping['normal'][0:1], opts,
                      checkpoint=cancel_search)
    assert len(calls) == 3 and calls[-1] > 0


def test_options_are_explicit_finite_and_bounded():
    for value in ({}, {'max_distance_m': float('nan')}, {'max_distance_m': 1},
                  {'max_distance_m': .001, 'max_normal_angle_deg': 180}):
        with pytest.raises(ValueError): SurfaceTransferOptions.model_validate(value)


def test_search_chooses_nearest_admissible_facet():
    # A nearby tiny facet cannot safely carry the force couple; a larger facet
    # within the same declared distance/normal/local-offset bounds can.
    xyz = np.array([[[0,0,0], [.001,0,0], [0,.001,0]],
                    [[0,0,-.0001], [.1,0,-.0001], [0,.1,-.0001]]], float)
    index = SurfaceIndex(dict(xyz=xyz, normal=np.array([[0,0,1], [0,0,1]], float)))
    point = np.array([.0002,.0002,.0003])
    j, _, distance = index.nearest(point, np.array([[0,0,1.]]), SurfaceTransferOptions(max_distance_m=.001))
    assert j == 1 and distance == pytest.approx(.0004)
    with pytest.raises(ValueError, match='local facet-size'):
        index.nearest(point, np.array([[0,0,1.]]), SurfaceTransferOptions(max_distance_m=.00035))
