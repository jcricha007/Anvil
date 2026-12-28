"""One-to-one planar patch coverage and explicit sample selection."""
from hashlib import sha256
import numpy as np
from .coreweave_review import digest
from .coreweave_resultants import checked_patch
from .composite_laminates import ZoneSource, MappedZoneSource


def _area(poly):
    if len(poly) < 3:
        return 0.
    p = np.asarray(poly) - poly[0]
    return float(p[:, 0] @ np.roll(p[:, 1], -1) - p[:, 1] @ np.roll(p[:, 0], -1))/2


def intersection(subject, clip):
    """Sutherland-Hodgman intersection against a convex CCW polygon."""
    points = list(subject)
    for a, b in zip(clip, np.roll(clip, -1, axis=0)):
        if not points:
            break
        x, y = b-a
        def side(p):
            return x*(p[1]-a[1])-y*(p[0]-a[0])
        old, points = points, []
        p = old[-1]
        for q in old:
            s, t = side(p), side(q)
            if (s < 0) != (t < 0):
                points.append(p+(q-p)*(s/(s-t)))
            if t >= 0:
                points.append(q)
            p = q
    return points


def _clip(subject, clip):
    return abs(_area(intersection(subject, clip)))


def _pairs(left, right, same=False):
    low, high = right.min(axis=1), right.max(axis=1)
    count = 0
    for i, p in enumerate(left):
        candidates = np.flatnonzero(np.all((low < p.max(axis=0)) & (high > p.min(axis=0)), axis=1))
        for j in candidates:
            if same and j <= i:
                continue
            count += 1
            if count > 100000:
                raise ValueError('Split this patch into smaller regions for coverage review.')
            yield i, j, _clip(p, right[j])


def coverage(triangles, quads):
    for group in (triangles, quads):
        if not len(group) or not np.isfinite(group).all():
            raise ValueError('Empty or invalid projected geometry.')
        for p in group:
            edges = np.roll(p, -1, axis=0)-p
            turns = edges[:, 0]*np.roll(edges[:, 1], -1)-edges[:, 1]*np.roll(edges[:, 0], -1)
            if min(turns) <= 0:
                raise ValueError('Use convex, consistently oriented elements.')
        for i, j, a in _pairs(group, group, True):
            if a > 1e-8*min(_area(group[i]), _area(group[j])):
                raise ValueError('Overlapping surface or element coverage.')
    total = np.zeros(len(triangles))
    used = np.zeros(len(quads))
    for i, j, a in _pairs(triangles, quads):
        total[i] += a
        used[j] += a
    for actual, group in ((total, triangles), (used, quads)):
        expected = np.array([_area(p) for p in group])
        if not np.allclose(actual, expected, rtol=1e-8, atol=0):
            raise ValueError('Incomplete patch coverage. Check common global coordinates and region boundaries.')
    return float(total.sum())


def prepare(raw, source, directory, patch):
    from oxcart_coreweave.geometry_project import decode_project
    project = decode_project(raw)
    origin = ZoneSource.model_validate(source)
    section = origin.section
    if sha256(raw).hexdigest() != section.project_sha256:
        raise ValueError('Source project changed. Import the saved zone again.')
    axes = np.array([section.x, section.y, section.z])
    recovered = checked_patch(directory, patch, axes.tolist())
    mesh = recovered['xyz']
    triangles = np.asarray([[f.points_mm[i] for i in tri] for f in project.preview.faces
                            if f.id in section.faces for tri in f.triangles])*1e-3
    ref = triangles[0, 0]
    if np.max(abs((mesh-ref) @ axes[2])) > 1e-8:
        raise ValueError('Offset midplanes are unsupported.')
    corners = mesh[:, :4]
    if np.max(abs(mesh[:, 4:] - (corners+np.roll(corners, -1, axis=1))/2)) > 1e-10:
        raise ValueError('Use straight edges with centered midside nodes.')
    area = coverage((triangles-ref) @ axes[:2].T, (corners-ref) @ axes[:2].T)
    if not np.isclose(area, recovered['area_weights'].sum(), rtol=1e-8, atol=0):
        raise ValueError('Integrated and projected areas disagree.')
    recovered['section_sha256'] = origin.section_sha256
    return recovered


def accept(draft, recovered, sample):
    """Bind one complete load vector. Zero denotes the explicit area average."""
    if draft['origin']['section_sha256'] != recovered['section_sha256']:
        raise ValueError('Zone changed after coverage review.')
    values = recovered['values'].reshape(-1, 6)
    weights = recovered['area_weights'].ravel()
    if type(sample) is not int or not 0 <= sample <= len(values):
        raise ValueError('Unknown integration station.')
    data = {k: recovered[k] for k in ('case','mesh','evidence','patch')}
    data.update(area_m2=float(weights.sum()), sample=sample,
                field_sha256=digest([recovered['elements'].tolist(), values.tolist(), weights.tolist()]))
    if sample:
        index = sample-1
        data.update(element=int(recovered['elements'][index//9])+1, station=index%9+1,
                    position_m=recovered['positions'].reshape(-1, 3)[index].tolist())
        selected = values[index]
    else:
        selected = np.average(values, axis=0, weights=weights)
    data['resultants'] = selected.tolist()
    source = dict(draft['origin'], kind='mapped-zone', mapping=data)
    return dict(draft, origin=MappedZoneSource.model_validate(source).model_dump(mode='json'),
                loads=list(map(str, selected.tolist())))
