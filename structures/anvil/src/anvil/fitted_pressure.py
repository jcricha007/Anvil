"""Find a compatible structural face for every pressure integration point."""
import numpy as np
from scipy.spatial import cKDTree


def boundary(t):
    if t.shape[1] == 10:
        from .solids import FACES
        faces = t[:, FACES].reshape(-1, 6)
    else:
        faces = t[:, ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))].reshape(-1, 3)
    _, i, counts = np.unique(np.sort(faces[:, :3], axis=1), axis=0, return_index=True, return_counts=True)
    if counts.max() > 2:
        raise ValueError("Non-manifold structural surface.")
    return faces[i[counts == 1]]


def normal(q):
    v = np.cross(q[:, 1]-q[:, 0], q[:, 2]-q[:, 0])
    length = np.linalg.norm(v, axis=1)
    if not np.isfinite(length).all() or length.min() < 1.e-16:
        raise ValueError("Invalid wall triangle.")
    return v/length[:, None], length/2


def projection(q, points, normals):
    """Closest points on the closed triangles, in barycentric coordinates."""
    v = q[:, 1]-q[:, 0]
    w = q[:, 2]-q[:, 0]
    d = points-q[:, 0]
    def dot(a, b):
        return np.einsum("ij,ij->i", a, b)
    size = dot(np.cross(v, w), normals)
    u = dot(np.cross(d, w), normals)/size
    s = dot(np.cross(v, d), normals)/size
    weights = np.column_stack((1-u-s, u, s))
    outside = np.min(weights, axis=1) < 0.
    if outside.any():
        xyz, p = q[outside], points[outside]
        best = np.full(len(xyz), np.inf)
        clipped = np.zeros((len(xyz), 3))
        for i, j in ((0, 1), (1, 2), (2, 0)):
            edge = xyz[:, j]-xyz[:, i]
            alpha = np.clip(dot(p-xyz[:, i], edge)/dot(edge, edge), 0, 1)
            delta = xyz[:, i]+alpha[:, None]*edge-p
            distance = dot(delta, delta)
            keep = distance < best
            best[keep] = distance[keep]
            clipped[keep] = 0.
            clipped[keep, i] = 1-alpha[keep]
            clipped[keep, j] = alpha[keep]
        weights[outside] = clipped
    closest = np.einsum("ij,ijk->ik", weights, q)
    return weights, np.linalg.norm(closest-points, axis=1)


class FaceIndex:
    def __init__(self, x, cells, bodies):
        self.bodies = bodies
        surfaces = [boundary(cells[b["first"]:b["stop"]]) for b in self.bodies]
        self.ids = np.repeat(np.arange(len(surfaces)), [len(f) for f in surfaces])
        self.faces = np.concatenate(surfaces)
        self.xyz = x[self.faces[:, :3]]
        self.n, self.area = normal(self.xyz)
        centres = self.xyz.mean(axis=1)
        radius = np.linalg.norm(self.xyz-centres[:, None], axis=2).max(axis=1)
        bands = np.ceil(np.log2(radius))
        self.groups = []
        for level in np.unique(bands)[::-1]:
            ix = np.flatnonzero(bands == level)
            self.groups.append((cKDTree(centres[ix]), ix, radius[ix].max()))

    def locate(self, p, directions, gap, cosine):
        ids = np.full(len(p), -1)
        dist = np.full(len(p), gap)
        bary = np.zeros_like(p)
        # Every eligible face has its centre within the current distance
        # plus its bounding radius, including skinny leading-edge facets.
        for tree, index, radius in self.groups:
            for start in range(0, len(p), 1024):
                end = start+1024
                rows = tree.query_ball_point(p[start:end], radius+dist[start:end])
                count = [len(r) for r in rows]
                if not sum(count):
                    continue
                a = np.repeat(np.arange(start, start+len(rows)), count)
                b = index[np.concatenate(rows).astype(int)]
                ok = np.einsum("ij,ij->i", directions[a], self.n[b]) >= cosine
                a, b = a[ok], b[ok]
                if not len(a):
                    continue
                w, delta = projection(self.xyz[b], p[a], self.n[b])
                best = np.lexsort((b, delta, a))
                best = best[np.r_[True, np.diff(a[best]) != 0]]
                best = best[delta[best] <= dist[a[best]]]
                i = a[best]
                dist[i], ids[i], bary[i] = delta[best], b[best], w[best]
        return ids, dist, bary


class Surface(FaceIndex):
    def __init__(self, x, cells, bodies, targets):
        selected = [b for b in bodies if b["role"] in ("skin", "control_surface", "hatch")
                    and (not targets or b["name"] in targets)]
        if not selected or targets and set(targets) != {b["name"] for b in selected}:
            raise ValueError("Choose installed skins, hatches or control surfaces for WHISPER.")
        super().__init__(x, cells, selected)


def transfer(packet, x, t, bodies, *, targets=(), gap=.0005, cosine=.5, origin=(0., 0., 0.), collect=None):
    from .fitted_elasticity import wrench
    from .fitted_links import affine
    if (packet["format"] != "whisper-pressure-surface" or packet["units"] != "SI"
            or packet["frame"] != "+x aft, +y right, +z up" or packet["normal_convention"] != "solid_outward"):
        raise ValueError("Use WHISPER SI surfaces with solid-outward normals in aircraft axes.")
    xyz = np.asarray(packet["points_m"], float)
    tri = np.asarray(packet["triangles"])
    pressure = np.asarray(packet["absolute_pressure_pa"], float)-packet["reference_pressure_pa"]
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or tri.ndim != 2 or tri.shape[1] != 3
            or tri.dtype.kind not in "iu" or not 1 <= len(tri) <= 400000
            or tri.min() < 0 or tri.max() >= len(xyz) or pressure.shape != (len(xyz),)
            or not np.isfinite(pressure).all() or not np.isfinite(xyz).all()
            or len(np.unique(np.sort(tri, axis=1), axis=0)) != len(tri)
            or not 0 < gap <= .02 or not .1 <= cosine <= 1.):
        raise ValueError("Invalid pressure data, duplicate faces or invalid projection settings.")
    target = Surface(x, t, bodies, targets)
    xq, pq = xyz[tri], pressure[tri]
    directions, area = normal(xq)
    force = np.zeros_like(x)
    # Independently integrate linear pressure and its first moment in the CFD basis.
    consistent = -directions[:, None, :]*(area[:, None, None]/12)*(
        pq+pq.sum(axis=1, keepdims=True))[:, :, None]
    reference = wrench(xq.reshape(-1, 3), consistent.reshape(-1, 3), origin)
    scale = np.linalg.norm(consistent.reshape(-1, 3), axis=1).sum()
    if not scale > 0:
        raise ValueError("No differential pressure on the selected marker.")
    length = np.linalg.norm(np.ptp(x, axis=0))
    probe = np.column_stack((x[:, 1]*x[:, 2], x[:, 2]*x[:, 0], x[:, 0]*x[:, 1]))/length**2
    trees = []
    for b in target.bodies:
        nodes = np.arange(b["start"], b["end"])
        trees.append((nodes, cKDTree(x[nodes])))
    peak = square = work = 0.
    alignment = 1.
    sites = np.zeros(len(trees), dtype=int)
    areas = np.zeros(len(trees))
    for begin in range(0, len(tri), 8192):
        cut = slice(begin, begin+8192)
        q = xq[cut]
        if t.shape[1] == 10:
            # Linear pressure times quadratic face functions requires at least degree three.
            from .solids import TRI_Q
            rule, weights = map(np.asarray, zip(*TRI_Q))
            p = (rule@q).reshape(-1, 3)
            normals = np.repeat(directions[cut], len(rule), axis=0)
            pa = (pq[cut]@rule.T).ravel()
            da = (area[cut, None]*(2*weights)).ravel()
        else:
            p = ((q+q.mean(axis=1)[:, None, :])*.5).reshape(-1, 3)
            normals = np.repeat(directions[cut], 3, axis=0)
            pa = ((pq[cut]+pq[cut].mean(axis=1)[:, None])*.5).ravel()
            da = np.repeat(area[cut]/3, 3)
        df = -normals*(pa*da)[:, None]
        ids, distance, bary = target.locate(p, normals, gap, cosine)
        if (ids < 0).any():
            i = np.flatnonzero(ids < 0)[0]
            raise ValueError(f"Unmapped WHISPER site at {p[i].tolist()} m. Review axes, normal, "
                             "gap and selected skins. No partial loads were applied.")
        peak = max(peak, float(distance.max()))
        square += np.dot(distance**2, da)
        alignment = min(alignment, float(np.einsum("ij,ij->i", normals, target.n[ids]).min()))
        owners = target.ids[ids]
        for j, (nodes, tree) in enumerate(trees):
            mask = owners == j
            if not mask.any():
                continue
            areas[j] += da[mask].sum()
            sites[j] += mask.sum()
            faces = target.faces[ids[mask]]
            w = bary[mask]
            if faces.shape[1] == 6:
                w = np.column_stack((w*(2*w-1), 4*w*np.roll(w, -1, axis=1)))
            hit = np.einsum("ij,ijk->ik", w, x[faces])
            # Interpolate on the actual selected face. Transfer the offset couple
            # by a local affine correction on that body alone. Apply H transpose.
            base = np.einsum("ij,ijk->ik", w, probe[faces])
            f = df[mask]
            np.add.at(force, faces.ravel(), (w[:, :, None]*f[:, None, :]).reshape(-1, 3))
            offset = np.linalg.norm(hit-p[mask], axis=1) > 1.e-12
            delta = None
            if offset.any():
                limit = gap+np.linalg.norm(np.ptp(x[nodes], axis=0))
                a = affine(x, nodes, p[mask][offset], limit, tree=tree)
                b = affine(x, nodes, hit[offset], limit, tree=tree)
                delta = a-b
                force += delta.T@f[offset]
                base[offset] += delta@probe
            if collect is not None:
                sites_per_face = len(p)//len(q)
                slots = begin*sites_per_face+np.flatnonzero(mask)
                collect(p[mask], normals[mask], pa[mask], da[mask], faces, w, offset, delta, slots)
            work += float((base*f).sum())
    mapped = wrench(x, force, origin)
    errors = dict(force=float(np.linalg.norm(np.subtract(reference["force_n"], mapped["force_n"]))/scale),
                  moment=float(np.linalg.norm(np.subtract(reference["moment_nm"], mapped["moment_nm"]))/(scale*length)),
                  work=float(abs(work-(probe*force).sum())/(scale*max(1., abs(probe).max()))))
    if not np.isfinite(force).all() or not max(errors.values()) <= 1.e-9:
        raise ValueError(f"WHISPER transfer failed conservation checks {errors}.")
    coverage = {b["name"]: dict(points=int(sites[j]), area_m2=float(areas[j])) for j, b in enumerate(target.bodies)}
    return force, dict(marker=packet["marker"], reference_pa=packet["reference_pressure_pa"],
        source_run_id=packet["source_run_id"], source=reference, mapped=mapped, relative_errors=errors,
        triangles=len(tri), area_m2=float(area.sum()), max_gap_m=peak, rms_gap_m=float(np.sqrt(square/area.sum())),
        minimum_cosine=alignment, coverage=coverage)
