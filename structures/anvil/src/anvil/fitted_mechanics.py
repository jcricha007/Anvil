"""Sparse restrained assembly with explicit floating pin and equipment coordinates."""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

from .fitted_elasticity import tangent


def system(view, *, limit=180000):
    data = view["preview"]["data"]
    if data["setup"].get("free_flight") or not len(view["fixed"]):
        raise ValueError("This study needs physical supports. Select a restrained assembly.")
    x, cells = view["x"], view["cells"]
    if len(x) > limit:
        raise ValueError(f"Select a smaller study with at most {limit:,} nodes.")
    k = tangent(x, cells, data["bodies"], *view["operators"])
    if hasattr(k, "upper"):
        up = k.upper()
        k = up+up.T-sparse.diags(up.diagonal())
    mask = np.ones(k.shape[0], dtype=bool)
    mask[(3*view["fixed"][:, None]+np.arange(3)).ravel()] = False
    if not mask.any():
        raise ValueError("No free degrees of freedom.")
    return k.tocsr(), mask


def factor(matrix):
    if not np.all(matrix.diagonal() > 0):
        raise ValueError("Unrestrained or invalid system.")
    scale = matrix.diagonal()**-.5
    s = sparse.diags(scale)
    try:
        lu = splu((s@matrix@s).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.,
                  options={"SymmetricMode": True})
    except RuntimeError as exc:
        raise ValueError("Check the assembly for a free mechanism.") from exc
    if not np.all(lu.U.diagonal() > 1.e-13):
        raise ValueError("Ill-conditioned or indefinite stiffness. Review the supports.")
    return lambda v: scale*lu.solve(scale*v)


def expand(values, mask):
    out = np.zeros(len(mask))
    out[mask] = values
    return out


def check_residual(internal, rhs, mask):
    residual = internal-rhs
    error = float(np.linalg.norm(residual[mask])/max(np.linalg.norm(rhs[mask]), 1.e-15))
    if not np.isfinite(residual).all() or not error < 1.e-5:
        raise ValueError(f"Free equilibrium failed ({error:.3g}).")
    return error
