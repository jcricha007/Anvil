"""Straight-sided C3D10 elements. Keep each part's edge ownership separate."""
import numpy as np
from scipy import sparse

from .solids import EDGES, GAUSS, shape

MAX_NODES = 1_400_000
MAX_CELLS = 800_000
DERIVATIVES = np.array([shape(point)[1] for point in GAUSS])
MASS_WEIGHTS = np.array([-.05]*4+[.2]*6)


def elevate(x, t):
    """CCX/VTK order. The six new nodes are shared by every incident cell."""
    if t.ndim != 2 or t.shape[1] != 4 or t.min() < 0 or t.max() >= len(x):
        raise ValueError("Invalid linear parent tetrahedra.")
    edges = np.sort(t[:, EDGES].reshape(-1, 2), axis=1)
    keys, indices = np.unique(edges[:, 0].astype(np.int64)*len(x)+edges[:, 1], return_inverse=True)
    p, q = np.divmod(keys, len(x))
    nodes = np.vstack((x, .5*(x[p]+x[q])))
    cells = np.column_stack((t, len(x)+indices.reshape(-1, 6))).astype(np.int32)
    return nodes, cells


def upgrade(x, t, bodies):
    xyz, cells, members = [], [], []
    offset = 0
    for b in bodies:
        nodes = x[b["start"]:b["end"]]
        element = t[b["first"]:b["stop"]]-b["start"]
        xx, tt = elevate(nodes, element)
        if offset+len(xx) > MAX_NODES:
            raise ValueError("Quadratic mesh exceeds 1,400,000 nodes. Increase the global size or reduce local radii.")
        members.append(dict(b, start=offset, corner_end=offset+len(nodes), end=offset+len(xx)))
        xyz.append(xx)
        cells.append(tt+offset)
        offset += len(xx)
    return np.concatenate(xyz), np.concatenate(cells), members


def validate(x, t, count):
    if not 4 <= count < len(x) or t.shape[1] != 10:
        raise ValueError("Invalid C3D10 part.")
    original, connectivity = elevate(x[:count], t[:, :4])
    if not np.array_equal(t, connectivity) or not np.array_equal(x, original):
        raise ValueError("Invalid or unshared C3D10 midside nodes.")


def derivatives(points):
    """Spatial shape gradients at the four exact degree-two integration sites."""
    edge = points[:, 1:4]-points[:, :1]
    det = np.linalg.det(edge)
    if not np.isfinite(det).all() or np.any(det <= 0):
        raise ValueError("Invalid C3D10 corner Jacobian.")
    return DERIVATIVES[None, ...] @ np.linalg.inv(edge).transpose(0, 2, 1)[:, None], det/6


def integrate(x, t, u, card, internal=None):
    """Return peak IP stress per element and integrated volume. No global matrix needed."""
    from .fitted_elasticity import lame
    lam, mu = lame(card)
    peak, volume = np.empty(len(t)), np.empty(len(t))
    for start in range(0, len(t), 6000):
        sl = slice(start, start+6000)
        cells = t[sl]
        g, vol = derivatives(x[cells[:, :4]])
        volume[sl] = vol
        du = u[cells].transpose(0, 2, 1)[:, None] @ g
        sigma = mu*(du+du.swapaxes(2, 3))+lam*np.trace(du, axis1=2, axis2=3)[:, :, None, None]*np.eye(3)
        if internal is not None:
            forces = np.sum(g @ sigma, axis=1)*(vol*.25)[:, None, None]
            np.add.at(internal, cells.ravel(), forces.reshape(-1, 3))
        dev = sigma-np.trace(sigma, axis1=2, axis2=3)[:, :, None, None]*np.eye(3)/3
        peak[sl] = np.sqrt(1.5*np.sum(dev**2, axis=(2, 3)).max(axis=1))
    return peak, volume


def _upper(x, cells, card):
    """Assemble one upper block triangle without a 900-entry COO per element."""
    from .fitted_elasticity import lame
    lam, mu = lame(card)
    size = len(x)
    i, j = np.triu_indices(10)
    left, right = cells[:, i], cells[:, j]
    flip = left > right
    key = np.minimum(left, right).astype(np.int64)*size+np.maximum(left, right)
    del left, right
    unique, inverse = np.unique(key, return_inverse=True)
    del key
    inverse = inverse.reshape(-1, len(i))
    row, col = np.divmod(unique, size)
    data = np.zeros((len(row), 3, 3))
    for start in range(0, len(cells), 2400):
        sl = slice(start, start+2400)
        d, vol = derivatives(x[cells[sl, :4]])
        g = d.reshape(-1, 4, 30)
        product = (g.transpose(0, 2, 1) @ g).reshape(-1, 10, 3, 10, 3)
        p = product.transpose(0, 1, 3, 2, 4)[:, i, j]*(vol/4)[:, None, None, None]
        arr = lam*p+mu*p.swapaxes(-1, -2)+mu*np.trace(p, axis1=2, axis2=3)[:, :, None, None]*np.eye(3)
        arr[flip[sl]] = arr[flip[sl]].swapaxes(-1, -2)
        np.add.at(data, inverse[sl].ravel(), arr.reshape(-1, 3, 3))
    diag = row == col
    data[diag, 1, 0] = data[diag, 2, 0] = data[diag, 2, 1] = 0.
    ptr = np.r_[0, np.cumsum(np.bincount(row, minlength=size))]
    upper = sparse.bsr_matrix((data, col, ptr), shape=(3*size, 3*size)).tocsr()
    upper.eliminate_zeros()
    return upper


class QuadraticSystem:
    """Factor just for a solve. Replay uses an independent quadrature matvec."""
    def __init__(self, x, t, bodies, cards, links, k):
        self.x, self.t, self.bodies, self.cards, self.links, self.k = x, t, bodies, cards, links, k
        self.shape = (3*len(x),)*2

    def __matmul__(self, vector):
        u = vector.reshape(-1, 3)
        out = self.links.T@(self.k[:, None]*(self.links@u))
        for b in self.bodies:
            cells = self.t[b["first"]:b["stop"]]
            integrate(self.x, cells, u, self.cards[b["name"]], out)
        return out.ravel()

    def upper(self):
        blocks = []
        for b in self.bodies:
            cells = self.t[b["first"]:b["stop"]]-b["start"]
            blocks.append(_upper(self.x[b["start"]:b["end"]], cells, self.cards[b["name"]]))
        # Concatenation in CSR avoids materializing two additional global COO arrays.
        offsets = np.cumsum([0]+[m.nnz for m in blocks])
        matrix = sparse.csr_matrix((np.concatenate([a.data for a in blocks]),
            np.concatenate([a.indices+3*b["start"] for a, b in zip(blocks, self.bodies)]),
            np.concatenate([*[a.indptr[:-1]+int(n) for a, n in zip(blocks, offsets)], [int(offsets[-1])]])),
            shape=self.shape)
        del blocks
        bond = sparse.triu(self.links.T@sparse.diags(self.k)@self.links, format="csr")
        result = matrix+sparse.kron(bond, sparse.eye(3), format="csr")
        result.sum_duplicates()
        result.sort_indices()
        return result

    def solve(self, load, fixed):
        from .fitted_direct import solve_upper
        from .fitted_elasticity import solve
        import os
        path = os.environ.get("ANVIL_MKL_RT")
        if not path:
            if len(load) > 260000:
                raise ValueError("Large C3D10 solves require the absolute ANVIL_MKL_RT path to Intel oneMKL. "
                                 "Use a smaller mesh with SciPy or select the native runtime.")
            upper = self.upper()
            return solve(upper+upper.T-sparse.diags(upper.diagonal()), load, fixed)
        free = np.ones(len(load), dtype=bool)
        free[fixed] = False
        mask = np.repeat(free, 3)
        f = load.ravel()[mask]
        if not np.any(f):
            raise ValueError("No force on any free degree of freedom.")
        matrix = self.upper()[mask][:, mask]
        u = np.zeros_like(load)
        u[free] = solve_upper(matrix, f, path).reshape(-1, 3)
        return u
