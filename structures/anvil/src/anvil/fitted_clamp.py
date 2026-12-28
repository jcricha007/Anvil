"""Quasi-static clamp branches in parallel with a retained elastic bond."""
import numpy as np
from pydantic import Field, FiniteFloat
from scipy import sparse
from scipy.optimize import root

from .models import Record
from .fitted_bearing import split
from .fitted_mechanics import system, factor, expand, check_residual


class ClampTrial(Record):
    joint: str = Field(min_length=1)
    normal_b_to_a: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    preload_n: FiniteFloat = Field(gt=0, le=1.e9)
    friction: FiniteFloat = Field(ge=0, le=2)
    normal_n_m: FiniteFloat = Field(gt=0, le=1.e13)
    shear_n_m: FiniteFloat = Field(gt=0, le=1.e13)
    increments: int = Field(default=12, ge=1, le=100, strict=True)


def law(d, slip, n, weights, p):
    # d is a minus b. At zero displacement the initial clamp is self-balanced.
    opening = d@n
    contact = np.maximum(p.preload_n-p.normal_n_m*opening, 0.)*weights
    tangential = d-opening[:, None]*n
    elastic = tangential-slip
    travel = np.linalg.norm(elastic, axis=1)
    limit = p.friction*contact/(weights*p.shear_n_m)
    sliding = travel > limit
    elastic[sliding] *= (limit[sliding]/travel[sliding])[:, None]
    force = (weights*p.preload_n-contact)[:, None]*n+(weights*p.shear_n_m)[:, None]*elastic
    # While open the surfaces lose their tangential reference.
    return force, tangential-elastic, contact, sliding & (contact > 0.)


def run(view, settings, progress):
    p = ClampTrial.model_validate(settings)
    n = np.asarray(p.normal_b_to_a)
    if np.linalg.norm(n) < 1.e-9:
        raise ValueError("Specify the clamp normal from member B to A.")
    n = n/np.linalg.norm(n)
    groups = view["preview"]["data"]["audit"]["connectors"]
    rows = [g for g in groups if g["kind"] == "adhesive" and g["label"] == p.joint]
    if len(rows) != 1 or not 1 <= rows[0]["count"] <= 64:
        raise ValueError("Select one reviewed adhesive patch with 1 to 64 sites.")
    g = rows[0]
    sub = slice(g["first"], g["first"]+g["count"])
    _, links, stiffness = view["operators"]
    sites = split(links)[0][sub]
    weights = stiffness[sub]/stiffness[sub].sum()
    if np.any(weights <= 0):
        raise ValueError("Invalid tributary stiffness.")
    K, free = system(view)
    H = sparse.kron(sites, sparse.eye(3), format="csr")
    H = sparse.hstack((H, sparse.csr_matrix((H.shape[0], len(free)-H.shape[1]))), format="csr")
    B = H[:, free].tocsr()
    rhs = np.pad(view["applied"].ravel(), (0, len(free)-view["applied"].size))
    inverse = factor(K[free][:, free])
    progress("Condensing the selected clamp interface")
    start = B@inverse(rhs[free])
    C = np.column_stack([B@inverse(row.toarray().ravel()) for row in B])
    slip = np.zeros((len(weights), 3))
    x = np.zeros_like(start)
    history = []
    for i in range(1, p.increments+1):
        scale = i/p.increments

        def mismatch(y):
            force = law(y.reshape(-1, 3), slip, n, weights, p)[0]
            return y+C@force.ravel()-start*scale

        trial = root(mismatch, x, method="hybr", tol=1.e-10)
        x = trial.x
        if not np.linalg.norm(mismatch(x)) <= 1.e-8*max(1.e-12, np.linalg.norm(start)*scale):
            raise ValueError(f"Clamp equilibrium failed at load step {i}. Review stiffness and increments.")
        old = slip
        traction, slip, normal, sliding = law(x.reshape(-1, 3), old, n, weights, p)
        history.append(dict(fraction=scale, compression_n=float(normal.sum()),
                            open_fraction=float(weights[normal <= 0].sum()),
                            sliding_fraction=float(weights[sliding].sum()),
                            peak_slip_mm=float(1000*np.linalg.norm(slip[normal > 0], axis=1).max(initial=0.))))
    z = expand(inverse(rhs[free]-B.T@traction.ravel()), free)
    jump = (H@z).reshape(-1, 3)
    actual = law(jump, old, n, weights, p)[0]
    error = check_residual(K@z+H.T@actual.ravel(), rhs, free)
    bond = jump*stiffness[sub, None]
    shear = bond-(bond@n)[:, None]*n
    u = z[:view["x"].size].reshape(-1, 3)
    return dict(history=history, relative_residual=error, adhesive_tension_n=float(np.maximum(bond@n, 0.).sum()),
                adhesive_shear_demand_n=float(np.linalg.norm(shear, axis=1).sum()),
                peak_motion_mm=float(1000*np.linalg.norm(u, axis=1).max()),
                initial_motion_mm=float(1000*np.linalg.norm(view["u"], axis=1).max()))
