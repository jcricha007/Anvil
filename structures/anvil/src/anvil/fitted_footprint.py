"""Area-averaged interpolation for the two faces of a wing-root bond."""
import numpy as np
from scipy.sparse import csr_matrix


def root_samples(patch, area_m2, radius_mm, holes):
    """Average paired offsets in equal-area annuli in the HELIX span-normal plane."""
    xyz = patch[:, :3]
    # The measured integration weights set an upper bound on disk area.
    radii = np.minimum(.001*radius_mm, np.sqrt(area_m2*patch[:, 3]/patch[:, 3].sum()/np.pi))
    r = np.sqrt((np.arange(3)+.5)/3)
    theta = np.pi*(np.arange(6)[None, :]+.5*np.arange(3)[:, None])/6
    delta = np.zeros((3, 6, 3))
    delta[:, :, 0] = r[:, None]*np.cos(theta)
    delta[:, :, 2] = r[:, None]*np.sin(theta)
    offset = radii[:, None, None]*delta.reshape(1, 18, 3)
    pairs = np.stack((xyz[:, None]+offset, xyz[:, None]-offset), axis=2)
    keep = np.ones(pairs.shape[:2], dtype=bool)
    for hole in holes:
        direction = np.array([float(hole["n"+k]) for k in "xyz"])
        centre = np.array([float(hole[k+"_mm"]) for k in "xyz"])*.001
        if not np.isclose(np.linalg.norm(direction), 1.):
            raise ValueError("Invalid drill axis for the root footprint.")
        distance = np.linalg.norm(np.cross(pairs-centre, direction), axis=-1)
        keep &= np.all(distance > float(hole["hole_mm"])*.0005, axis=2)
    # Drop both members of a pair to preserve its centre and torque.
    count = 2*keep.sum(axis=1)
    if (count < 6).any():
        raise ValueError("Root samples overlap a bore. Review the radius or use distributed HELIX adhesive.")
    points = pairs[keep].reshape(-1, 3)
    avg = csr_matrix((np.repeat(1./count, count), np.arange(len(points)),
                      np.r_[0, np.cumsum(count)]), shape=(len(patch), len(points)))
    info = dict(limit_mm=float(radius_mm), min_radius_mm=float(radii.min()*1000),
                max_radius_mm=float(radii.max()*1000), samples=len(points),
                excluded_pairs=int((~keep).sum()))
    return points, avg, info


def transfer(x, ids, points, avg, limit, tree, centres):
    from .fitted_links import affine
    # Apply the identical averaging operator for interpolation and virtual work.
    H = avg@affine(x, ids, points, limit, tree=tree)
    if (np.max(np.abs(H@x-centres)) > 1.e-9 or
            np.max(np.abs(np.asarray(H.sum(axis=1)).ravel()-1.)) > 1.e-9):
        raise ValueError("Root transfer failed force or moment consistency.")
    return H


def peak_loads(view, part, ids):
    """Rank individual connector contributions at a peak cell's nodes.

    Values are norms across the local nodes, not a decomposition of stress.
    Opposite loads at different nodes must not disappear through cancellation.
    """
    from .fitted_bearing import split
    _, links, k = view["operators"]
    scalar, bolts = split(links)
    u = view["u"]
    selected = scalar[:, ids]
    load = (scalar@u)*k[:, None]
    rows = []
    for group in view["preview"]["data"]["audit"]["connectors"]:
        if group["kind"] == "bearing" or part not in (group["a"], group["b"]):
            continue
        sl = slice(group["first"], group["first"]+group["count"])
        forces = selected[sl].T@load[sl]
        magnitude = float(np.linalg.norm(forces))
        if magnitude:
            rows.append(dict(joint=group["label"], kind=group["kind"], norm_n=magnitude))
    for bolt in bolts:
        _, local, _ = np.intersect1d(bolt.nodes, ids, return_indices=True)
        if not len(local):
            continue
        magnitude = float(np.linalg.norm(bolt.response(u)[1][local]))
        if magnitude:
            rows.append(dict(joint=bolt.label, kind="bearing" if hasattr(bolt, "radial") else "mount correction",
                             norm_n=magnitude))
    return dict(applied_norm_n=float(np.linalg.norm(view["applied"][ids])),
                connections=sorted(rows, key=lambda r: -r["norm_n"])[:3])
