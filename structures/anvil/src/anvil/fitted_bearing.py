"""Area-weighted linear bore support with a floating rigid fastener per hole.

Bearing is radial, bilateral and linear. The separate axial bed represents
retention. There is no friction, resistance to spin, clearance or preload.
Only five rigid modes are needed. Rotation coordinates are scaled by radius.
"""
from dataclasses import dataclass

import numpy as np
from scipy import sparse

from .fitted_pressure import boundary


@dataclass
class Connections:
    scalar: sparse.csr_matrix
    bolts: list


def split(links):
    return (links.scalar, links.bolts) if isinstance(links, Connections) else (links, ())


def _xyz(row, prefix=""):
    return np.array([float(row[prefix+k+"_mm"]) for k in "xyz"])*.001


def wall(x, faces, row, centre, axis, radius):
    """Identify cylindrical faces from vertices, winding and measured grip."""
    start, end = _xyz(row), _xyz(row, "end_")
    length = float((end-start)@axis)
    if (not np.isfinite(length) or length <= 0 or not np.isclose(float(row["hole_mm"])*.0005, radius)
            or max(np.linalg.norm(np.cross(p-centre, axis)) for p in (start, end)) > 1.e-6):
        raise ValueError("Drill axis or diameter differs from the bore schedule.")
    # Filter only corners. Straight quadratic midsides lie on polygon chords.
    xyz = x[faces[:, :3]]
    delta = xyz-start
    along = delta@axis
    radial = delta-along[:, :, None]*axis
    on_wall = (np.abs(np.linalg.norm(radial, axis=2)-radius).max(axis=1) <= max(1.e-7, .002*radius))
    xyz = xyz[on_wall]
    if not len(xyz):
        raise ValueError("No fitted cylindrical bore wall. Review drilling and local resolution.")
    cross = np.cross(xyz[:, 1]-xyz[:, 0], xyz[:, 2]-xyz[:, 0])
    # Reject the rim and outside (convex) cylinders.
    keep = (np.einsum("ij,ij->i", cross, radial[on_wall].mean(axis=1)) < 0
            ) & (np.abs(cross@axis) < .1*np.linalg.norm(cross, axis=1))
    selected = faces[on_wall][keep]
    area = np.linalg.norm(cross[keep], axis=1)*.5
    coverage = float(area.sum()/(2*np.pi*radius*length))
    if not .85 <= coverage <= 1.15:
        raise ValueError(f"Insufficient or duplicate bore wall area ({coverage:.1%}). Review the hole and mesh.")
    # Positive tributary areas avoid the zero corner weights of a constant
    # traction on quadratic faces. Both rules preserve the face centroid.
    fraction = ([1/3]*3 if faces.shape[1] == 3 else [1/12]*3+[1/4]*3)
    ids, inverse = np.unique(selected.ravel(), return_inverse=True)
    weight = np.bincount(inverse, weights=(area[:, None]*fraction).ravel())
    dx = x[ids]-start
    direction = dx-(dx@axis)[:, None]*axis
    norm = np.linalg.norm(direction, axis=1)
    if (np.min(norm) < .8*radius or np.max(norm) > 1.01*radius
            or np.min(dx@axis) < -radius or np.max(dx@axis) > length+radius):
        raise ValueError("Bore nodes fall outside the measured grip.")
    direction /= norm[:, None]
    fabric = direction.T@(weight[:, None]*direction)/weight.sum()
    if (np.linalg.norm(direction.T@weight) > .1*weight.sum()
            or np.linalg.eigvalsh(fabric)[1] < .35):
        raise ValueError("Incomplete circumferential bore support.")
    return ids, weight, direction, coverage


class Bolt:
    def __init__(self, x, kit, joint, hole, faces, stiffness):
        self.label = joint["id"]+" #"+hole["index"]
        axis = np.array([float(hole["n"+k]) for k in "xyz"])
        centre = _xyz(hole)
        radius = float(hole["hole_mm"])*.0005
        if (not np.isfinite(centre).all() or not np.isclose(np.linalg.norm(axis), 1., atol=1.e-8)
                or not np.isfinite(radius) or radius <= 0):
            raise ValueError("Invalid measured hole geometry.")
        axis /= np.linalg.norm(axis)
        self.axis = axis
        self.clearance_mm = None
        if joint.get("diameter_mm"):
            delta = float(hole["hole_mm"])-float(joint["diameter_mm"])
            if not np.isfinite(delta) or delta < -1.e-8:
                raise ValueError("Invalid bore to pin clearance.")
            self.clearance_mm = max(0., delta/2)
        names = [joint["a"], joint["contact_body"]]
        if joint.get("fitting"):
            names.append(joint["fitting"])
        segments = [r for r in kit["bores"] if r["joint"] == joint["id"] and r["index"] == hole["index"]]
        if (len(segments) != len(names) or len(set(names)) != len(names)
                or {r["part"] for r in segments} != set(names)):
            raise ValueError("One drilled segment is required on every participating member.")
        self.members = {}
        blocks, nodes, vectors, areas = [], [], [], []
        for name in names:
            row = next(r for r in segments if r["part"] == name)
            ids, area, radial, coverage = wall(x, faces(name), row, centre, axis, radius)
            # Two identical sides in series give the nominal per-fastener
            # stiffness under pure translation with the bolt tilt held fixed.
            base = 2*stiffness*area/area.sum()
            tensor = 2*radial[:, :, None]*radial[:, None, :]+np.outer(axis, axis)
            blocks.append(base[:, None, None]*tensor)
            self.members[name] = dict(first=sum(map(len, nodes)), count=len(ids),
                                      wall_area_m2=float(area.sum()), coverage=coverage)
            nodes.append(ids)
            vectors.append(radial)
            areas.append(area)
        self.nodes, self.blocks = np.concatenate(nodes), np.concatenate(blocks)
        self.radial, self.area = np.concatenate(vectors), np.concatenate(areas)
        tangent = np.cross(axis, np.eye(3)[np.argmin(np.abs(axis))])
        tangent /= np.linalg.norm(tangent)
        lever = (x[self.nodes]-centre)/radius
        self.modes = np.zeros((len(lever), 3, 5))
        self.modes[:, :, :3] = np.eye(3)
        for j, direction in enumerate((tangent, np.cross(axis, tangent)), 3):
            self.modes[:, :, j] = np.cross(direction, lever)
        self.coupling = self.blocks@self.modes
        self.core = self.modes.reshape(-1, 5).T@self.coupling.reshape(-1, 5)
        if not np.isfinite(self.core).all() or np.linalg.cond(self.core) > 1.e10:
            raise ValueError("Ill-conditioned fastener support.")

    def response(self, u):
        trial = u[self.nodes]
        rhs = self.coupling.reshape(-1, 5).T@trial.ravel()
        slip = trial-self.modes@np.linalg.solve(self.core, rhs)
        return slip, np.einsum("nij,nj->ni", self.blocks, slip)

    def report(self, u):
        slip, force = self.response(u)
        sides = {}
        for name, member in self.members.items():
            cut = slice(member["first"], member["first"]+member["count"])
            radial = np.einsum("ij,ij->i", self.radial[cut], force[cut])
            sides[name] = dict(force_n=(-force[cut].sum(axis=0)).tolist(),
                               peak_radial_traction_pa=float(np.max(abs(radial)/self.area[cut])),
                               axial_n=float(-force[cut].sum(axis=0)@self.axis))
        return sides, float(np.linalg.norm(slip, axis=1).max())


def surfaces(x, bodies, cells):
    by_name = {b["name"]: b for b in bodies}
    cache = {}

    def faces(name):
        if name not in cache:
            body = by_name[name]
            cache[name] = boundary(cells[body["first"]:body["stop"]])
        return cache[name]
    return faces


class BearingSystem:
    """Augment the sparse system for solution. Condense locally during replay."""
    def __init__(self, base, bolts):
        self.base, self.bolts = base, bolts
        self.shape = base.shape

    def __matmul__(self, vector):
        result = (self.base@vector).reshape(-1, 3)
        for bolt in self.bolts:
            result[bolt.nodes] += bolt.response(vector.reshape(-1, 3))[1]
        return result.ravel()

    def upper(self):
        upper = (self.base.upper() if hasattr(self.base, "upper")
                 else sparse.triu(self.base, format="csr"))
        n = self.shape[0]
        indices, cols, values = [], [], []
        m = n
        for bolt in self.bolts:
            dof = 3*bolt.nodes[:, None]+np.arange(3)
            width = bolt.core.shape[0]
            aux = m+np.arange(width)
            m += width
            i, k = np.triu_indices(3)
            indices.extend((dof[:, i].ravel(), np.repeat(dof.ravel(), width), aux.repeat(width)))
            cols.extend((dof[:, k].ravel(), np.tile(aux, dof.size), np.tile(aux, width)))
            values.extend((bolt.blocks[:, i, k].ravel(), -bolt.coupling.ravel(), np.triu(bolt.core).ravel()))
        upper.resize((m, m))
        extra = sparse.coo_matrix((np.concatenate(values), (np.concatenate(indices), np.concatenate(cols))),
                                  shape=(m, m)).tocsr()
        result = upper+extra
        result.eliminate_zeros()
        result.sort_indices()
        return result

    def solve(self, load, fixed):
        import os
        from .fitted_direct import solve_upper
        from .fitted_elasticity import solve_sparse
        native = os.environ.get("ANVIL_MKL_RT")
        if len(load) > 260000 and not native:
            raise ValueError("Set ANVIL_MKL_RT or choose a local oneMKL library for this large solve.")
        matrix = self.upper()
        rhs = np.pad(load.ravel(), (0, matrix.shape[0]-load.size))
        mask = np.ones(len(rhs), dtype=bool)
        mask[(3*fixed[:, None]+np.arange(3)).ravel()] = False
        if not np.any(rhs[mask]):
            raise ValueError("No force on any free degree of freedom.")
        if native:
            u = np.zeros_like(rhs)
            u[mask] = solve_upper(matrix[mask][:, mask], rhs[mask], native)
        else:
            full = matrix+matrix.T-sparse.diags(matrix.diagonal())
            u = solve_sparse(full, rhs, mask)
        return u[:load.size].reshape(-1, 3)
