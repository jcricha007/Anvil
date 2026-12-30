"""Distributed linear spring layers on two coincident, axis-aligned faces."""
import numpy as np
from scipy.sparse import csr_matrix

from .fitted_pressure import FaceIndex


def sample(patch):
    axis = "XYZ".index(patch.normal_a[1])
    direction = np.eye(3)[axis]*(1 if patch.normal_a[0] == "+" else -1)
    n = patch.divisions
    if patch.rectangle_mm:
        # Composite two-point Gauss rule with equal weights on a uniform grid.
        s = ((np.arange(n)[:, None]+.5+np.array([-1., 1.])/np.sqrt(12))/n-.5).ravel()
        uv = np.stack(np.meshgrid(s, s), axis=-1).reshape(-1, 2)*patch.rectangle_mm
    else:
        ri, ro = patch.radii_mm
        r = np.sqrt(ri**2+(ro**2-ri**2)*(np.arange(n)+.5)/n)
        theta = (np.arange(4*n)+.5)*np.pi/(2*n)
        uv = (r[:, None, None]*np.column_stack((np.cos(theta), np.sin(theta)))).reshape(-1, 2)
    xyz = np.tile(np.asarray(patch.centre_mm, float), (len(uv), 1))
    xyz[:, np.arange(3) != axis] += uv
    return xyz*.001, direction


def face_rows(index, x, points, normal):
    ids, _, w = index.locate(points, np.broadcast_to(normal, points.shape), 1.e-9, 1.-1.e-9)
    if np.any(ids < 0):
        raise ValueError("Incomplete coincident face coverage. Check footprint, gaps and outward normal.")
    faces = index.faces[ids]
    if faces.shape[1] == 6:
        w = np.column_stack((w*(2*w-1), 4*w*np.roll(w, -1, axis=1)))
    row = csr_matrix((w.ravel(), faces.ravel(), np.arange(0, w.size+1, w.shape[1])),
                     shape=(len(w), len(x)))
    row.eliminate_zeros()
    if (np.max(np.abs(row@x-points)) > 1.e-10 or
            np.max(np.abs(np.asarray(row.sum(axis=1))-1.)) > 1.e-12):
        raise ValueError("Finite patch does not preserve force and moment.")
    return row


def pair(x, cells, bodies, a, b, mode, patch, sites, cache):
    if cells is None:
        raise ValueError("Provide the installed tetrahedra for face transfer.")
    points, normal = sample(patch)
    if mode == "scheduled" and patch.radii_mm:
        centre = np.asarray(patch.centre_mm)*.001
        radius = np.linalg.norm(sites-centre, axis=1)
        if (np.linalg.norm(sites.mean(axis=0)-centre) > 1.e-9 or
                np.max(abs((sites-centre)@normal)) > 1.e-9 or
                abs(radius.mean()-patch.radii_mm[0]*.001) > 1.e-9):
            raise ValueError("Match the scheduled fastener centre, axis and hole radius.")
    elif mode == "adhesive" and patch.rectangle_mm:
        if np.max(abs((sites-points.mean(axis=0))@normal)) > 1.e-9:
            raise ValueError("The scheduled bond is on another plane.")
    else:
        raise ValueError("Select a bonded rectangle or an undrilled scheduled seat.")
    rows = []
    for member, direction in ((a, normal), (b, -normal)):
        if member not in cache:
            cache[member] = FaceIndex(x, cells, [body for body in bodies if body["name"] == member])
        rows.append(face_rows(cache[member], x, points, direction))
    return points, *rows
