"""Planar face masks in installed metres, independent of mesh numbering."""
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat

from .models import Record


class Footprint(Record):
    member: str = Field(min_length=1)
    normal: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
    plane_mm: FiniteFloat
    lower_mm: tuple[FiniteFloat, FiniteFloat]
    upper_mm: tuple[FiniteFloat, FiniteFloat]
    tolerance_fraction: FiniteFloat = Field(default=1.e-5, gt=0., le=.01)


def cross(a, b):
    return a[..., 0]*b[..., 1]-a[..., 1]*b[..., 0]


def area(p):
    if len(p) < 3:
        return 0.
    return abs(cross(p[1:-1]-p[0], p[2:]-p[0]).sum())/2


def split(p, a, b, side):
    """Clip a convex polygon into the two half-planes of an oriented edge."""
    d = cross(b-a, p-a)*side
    d[abs(d) < 1.e-19] = 0.
    left, right = [], []
    for i, point in enumerate(p):
        if d[i-1]*d[i] < 0:
            hit = p[i-1]+(point-p[i-1])*d[i-1]/(d[i-1]-d[i])
            left.append(hit)
            right.append(hit)
        if d[i] >= 0:
            left.append(point)
        if d[i] <= 0:
            right.append(point)
    return np.array(left), np.array(right)


def cut(poly, mask):
    side = np.sign(cross(mask[1]-mask[0], mask[2]-mask[0]))
    if not side:
        raise ValueError("Degenerate masking triangle.")
    rest = []
    for i in range(3):
        poly, out = split(poly, mask[i-1], mask[i], side)
        if area(out) > 1.e-19:
            rest.append(out)
        if area(poly) <= 1.e-19:
            return rest, 0.
    return rest, area(poly)


def candidates(source, masks):
    from scipy.spatial import cKDTree
    centre = masks.mean(axis=1)
    tree = cKDTree(centre)
    radius = np.linalg.norm(masks-centre[:, None], axis=2).max()
    low, high = masks.min(axis=1), masks.max(axis=1)
    for i, tri in enumerate(source):
        mid = tri.mean(axis=0)
        ids = np.asarray(tree.query_ball_point(mid, radius+np.linalg.norm(tri-mid, axis=1).max()+1.e-12), int)
        ids = ids[((high[ids] > tri.min(axis=0)) & (low[ids] < tri.max(axis=0))).all(axis=1)]
        yield i, ids


def check_packet(packet, spec, coverage):
    axis = "XYZ".index(spec.normal[1])
    xyz = np.asarray(packet["points_m"])[np.asarray(packet["triangles"])]
    if np.max(abs(xyz[:, :, axis]-spec.plane_mm*.001)) > 1.e-9:
        raise ValueError("Pressure is off the reviewed plane.")
    vector = np.cross(xyz[:, 1]-xyz[:, 0], xyz[:, 2]-xyz[:, 0])
    if np.any(vector[:, axis]*(1 if spec.normal[0] == "+" else -1) <= 0):
        raise ValueError("Pressure normal differs from the reviewed plane.")
    uv = np.delete(xyz, axis, axis=2)
    lo, hi = np.array(spec.lower_mm)*.001, np.array(spec.upper_mm)*.001
    if np.any(lo >= hi) or np.any(uv < lo-1.e-9) or np.any(uv > hi+1.e-9):
        raise ValueError("Pressure extends outside the reviewed footprint.")
    if {k for k,v in coverage.items() if v["points"]} != {spec.member}:
        raise ValueError("Unexpected pressure receiving member.")
    for i, ids in candidates(uv, uv):
        for j in ids[ids < i]:
            if cut(uv[i], uv[j])[1] > 1.e-18:
                raise ValueError("Overlapping pressure triangles.")
    expected = float(np.prod(hi-lo))
    supplied = float(abs(vector[:, axis]).sum()/2)
    if abs(supplied-expected) > spec.tolerance_fraction*expected:
        raise ValueError(f"Incomplete pressure footprint. Mapped {supplied*1e6:g} of {expected*1e6:g} mm².")
    return dict(member=spec.member, expected_m2=expected, supplied_m2=supplied,
                uncovered_m2=max(0., expected-supplied), region=spec.model_dump(mode="json"))


def check_regions(footprints, markers):
    if footprints and set(footprints) != set(markers):
        raise ValueError("Declare one pressure footprint per marker.")
    past = []
    for item in footprints.values():
        for other in past:
            if (item.normal[1] == other.normal[1] and abs(item.plane_mm-other.plane_mm) < 1.e-6
                    and np.all(np.minimum(item.upper_mm, other.upper_mm) >
                               np.maximum(item.lower_mm, other.lower_mm))):
                raise ValueError("Overlapping pressure footprints.")
        past.append(item)


def exposed(view, item, faces, axis, sign, rule, preview=None):
    """Clip coincident opposite member skins, then integrate in the parent basis."""
    from .fitted_pressure import boundary, normal
    x = view["x"]
    masks = []
    for body in view["preview"]["data"]["bodies"]:
        if body["name"] == item.member:
            continue
        outer = boundary(view["cells"][body["first"]:body["stop"]])
        coords = x[outer[:, :3]]
        hit = (abs(coords[:, :, axis]-item.position_mm*.001).max(axis=1) <= 1.e-9)
        if hit.any():
            subset = coords[hit]
            mask = subset[normal(subset)[0][:, axis]*sign < -1.+1.e-9]
            if len(mask):
                masks.append(np.delete(mask, axis, axis=2))
    uv = np.delete(x[faces[:, :3]], axis, axis=2)
    points, weights = map(np.asarray, zip(*rule))
    if not masks:
        if preview is not None:
            preview.append(x[faces[:, :3]])
        return (np.repeat(faces, len(rule), axis=0), np.tile(points, (len(faces), 1)),
                np.outer(normal(x[faces[:, :3]])[1], weights*2).ravel())
    masks = np.vstack(masks)
    owners, values, areas = [], [], []
    for i, ids in candidates(uv, masks):
        parent = uv[i]
        parts = [parent]
        for j in ids:
            parts = [piece for part in parts for piece in cut(part, masks[j])[0]]
        for poly in parts:
            for k in range(2, len(poly)):
                tri = poly[[0, k-1, k]]
                a = area(tri)
                if a > 1.e-18:
                    coords = np.linalg.solve((parent[1:]-parent[0]).T, (tri-parent[0]).T).T
                    values.append(points@np.column_stack((1-coords.sum(axis=1), coords)))
                    if preview is not None:
                        preview.append(np.insert(tri,axis,item.position_mm*.001,axis=1)[None])
                    owners.append(i)
                    areas.append(a)
    if not owners:
        raise ValueError("Concealed thermal face. Choose an exposed surface.")
    return np.repeat(faces[owners], len(points), axis=0), np.vstack(values), np.outer(areas, weights*2).ravel()
