"""Restrained normal modes and proportional initial-stress buckling on installed meshes."""
from math import factorial, pi

import numpy as np
from scipy import sparse, linalg
from scipy.sparse.linalg import LinearOperator, eigsh, ArpackNoConvergence
from pydantic import Field

from .models import Record
from .solids import EDGES, shape
from .fitted_case import Setup
from .fitted_elasticity import gradients, lame
from .fitted_mechanics import expand, factor, system


class Options(Record):
    count: int = Field(strict=True, ge=1, le=12)


def mass_kernel(order):
    """Integrate the shape function products exactly using barycentric moments."""
    if order == 4:
        return (np.eye(4)+1)/20.
    if order != 10:
        raise ValueError("Use four or ten node tetrahedra.")
    polynomials = [[(-1, [i]), (2, [i, i])] for i in range(4)]+[[(4, [i, j])] for i, j in EDGES]

    def integral(indices):
        product = 6
        for i in range(4):
            product *= factorial(indices.count(i))
        return product/factorial(3+len(indices))

    return np.array([[sum(a*b*integral(i+j) for a, i in p for b, j in q)
                      for p in polynomials] for q in polynomials])


def initial_stress(points, u, card):
    """Integrate grad(N) sigma grad(N)^T. Compression is negative."""
    linear, volume = gradients(points[:, :4].reshape(-1, 3), np.arange(len(points)*4).reshape(-1, 4))
    if points.shape[1] == 10:
        # Exact cubic tetrahedron rule for straight quadratic solids.
        samples = [(-.8, np.full(4, .25))]+[(.45, p) for p in np.eye(4)/3+1/6]
        rule = [(w, shape(p)[1]@linear[:, 1:]) for w, p in samples]
    else:
        rule = [(1., linear)]
    lam, mu = lame(card)
    result = 0.
    for weight, g in rule:
        d = u.transpose(0, 2, 1)@g
        sigma = mu*(d+d.transpose(0, 2, 1))+lam*np.trace(d, axis1=1, axis2=2)[:, None, None]*np.eye(3)
        result = result+weight*(g@sigma@g.transpose(0, 2, 1))
    return result*volume[:, None, None]


def assemble(view, buckling, width):
    x, cells = view["x"], view["cells"]
    kernel = mass_kernel(cells.shape[1])
    result = []
    for b in view["preview"]["data"]["bodies"]:
        card = view["operators"][0][b["name"]]
        n = b["end"]-b["start"]
        block = sparse.csr_matrix((n, n))
        for i in range(b["first"], b["stop"], 8000):
            ids = cells[i:min(i+8000, b["stop"])]
            if buckling:
                values = -initial_stress(x[ids], view["u"][ids], card)
            else:
                _, v = gradients(x, ids[:, :4])
                values = (v*card.density_kg_m3)[:, None, None]*kernel
            local = ids-b["start"]
            j = np.repeat(local, ids.shape[1], axis=1)
            k = np.tile(local, (1, ids.shape[1]))
            block += sparse.coo_matrix((values.ravel(), (j.ravel(), k.ravel())), shape=(n, n)).tocsr()
        result.append(block)
    matrix = sparse.kron(sparse.block_diag(result), sparse.eye(3), format="csr")
    matrix.resize((width, width))
    return matrix


def equipment_rows(view, width):
    """Map structural motion to installed CG translation by virtual work."""
    from .fitted_equipment import distribute
    from .fitted_interfaces import ElasticMount
    from .fitted_bearing import split
    from .fitted_pressure import boundary
    from .fitted_equipment import patches, patch_nodes
    data = view["preview"]["data"]
    items = data["audit"]["sources"].get("equipment", {}).get("applied", [])
    x = view["x"]
    if not items:
        return
    settings = Setup.model_validate(data["setup"])
    start = x.size
    moving = {}
    for op in split(view["operators"][1])[1]:
        if isinstance(op, ElasticMount):
            moving[op.label] = (start, op)
        start += len(op.core)
    bodies = {b["name"]: b for b in data["bodies"]}
    for item in items:
        cg, name = np.asarray(item["cg_m"]), item["name"]
        if name in moving:
            offset, op = moving[name]
            xyz = x[op.nodes]
            origin = np.average(xyz, axis=0, weights=op.weights)
            r = (cg-origin)/np.linalg.norm(xyz-origin, axis=1).max()
            mapping = np.column_stack((np.eye(3), np.cross(np.eye(3), r).T))
            dof = offset+np.arange(6)
        else:
            ids, weights = [], []
            group = patches(settings.equipment.mounts[name])
            for patch in group:
                b = bodies[patch.part]
                surface = np.unique(boundary(view["cells"][b["first"]:b["stop"]]))
                selected = patch_nodes(x, surface, patch)
                ids.extend(selected)
                if len(group) > 1:
                    weights.extend([patch.stiffness_n_m/len(selected)]*len(selected))
            dof = (3*np.array(ids)[:, None]+np.arange(3)).ravel()
            mapping = np.array([distribute(x[ids], cg, unit, np.array(weights) if weights else None).ravel()
                                for unit in np.eye(3)])
        yield dof, mapping, item["mass_kg"]


def spectrum(K, action, count):
    """Largest positive reciprocal eigenvalues avoid inverting singular mass or stress."""
    n = K.shape[0]
    if n <= 120:
        vals, vectors = linalg.eigh(action(np.eye(n)), K.toarray())
    else:
        solve = factor(K)
        try:
            vals, vectors = eigsh(LinearOperator((n, n), matvec=action, dtype=float),
                k=count, M=K, Minv=LinearOperator((n, n), matvec=solve, dtype=float),
                which="LA", tol=1.e-9, maxiter=500, v0=np.random.default_rng(42).normal(size=n))
        except ArpackNoConvergence as exc:
            raise ValueError("Mode search did not converge. Check conditioning and mesh size.") from exc
    for i in np.argsort(-vals)[:count]:
        if vals[i] <= 0:
            continue
        mode = vectors[:, i]
        v = K@mode
        w = action(mode)/vals[i]
        residual = float(np.linalg.norm(v-w)/np.linalg.norm(v))
        if not residual <= 1.e-5:
            raise ValueError("Eigenvector residual exceeded the limit.")
        yield 1./float(vals[i]), mode, residual


def run(view, settings, progress, *, buckling=False, collect=None, prestress=0., tangent=None):
    count = Options.model_validate(settings).count
    K, free = system(view)
    if prestress:
        if buckling or not np.isfinite(prestress):
            raise ValueError("Select a finite preload for the modal study only.")
        progress("Adding initial stress from the installed equilibrium")
        # The buckling operator stores minus the geometric stiffness.
        K = K-prestress*assemble(view, True, len(free))
    if tangent is not None:
        try:
            tangent(K, free)
        except ValueError as exc:
            raise ValueError("Loaded tangent is unstable or ill-conditioned. Reduce preload.") from exc
    elif prestress:
        try:
            factor(K[free][:, free])
        except ValueError as exc:
            raise ValueError("Loaded tangent is unstable or ill-conditioned. Reduce preload.") from exc
    progress("Building initial-stress stiffness" if buckling else "Integrating consistent mass")
    metric = assemble(view, buckling, len(free))
    equipment = [] if buckling else list(equipment_rows(view, len(free)))
    restricted = metric[free][:, free]
    rhs = []
    for ids, H, mass in equipment:
        cols = np.flatnonzero(free[ids])
        rhs.append((np.searchsorted(np.flatnonzero(free), ids[cols]), H[:, cols], mass))

    def action(v):
        out = restricted@v
        for ids, H, mass in rhs:
            out[ids] += mass*(H.T@(H@v[ids]))
        return out

    rows = []
    data = view["preview"]["data"]
    for eigenvalue, v, residual in spectrum(K[free][:, free], action, count):
        full = expand(v, free)
        xyz = full[:view["x"].size].reshape(-1, 3)
        amplitude = np.linalg.norm(xyz, axis=1)
        ix = int(amplitude.argmax())
        if amplitude[ix] == 0:
            raise ValueError("Mode has no structural displacement.")
        part = next(b["name"] for b in data["bodies"] if b["start"] <= ix < b["end"])
        relative = {b["name"]: float(amplitude[b["start"]:b["end"]].max()/amplitude[ix])
                    for b in data["bodies"]}
        row = dict(peak_member=part, peak_node=ix, residual=residual, relative_motion=relative)
        if buckling:
            row["critical_load_multiplier"] = eigenvalue
        else:
            mass_motion = (metric@full)[:xyz.size].reshape(-1, 3).sum(axis=0)
            for ids, H, mass in equipment:
                mass_motion += mass*(H@full[ids])
            generalized = float(v@action(v))
            if not np.isfinite(generalized) or generalized <= 0.:
                raise ValueError("Nonpositive generalized modal mass.")
            if collect is not None:
                collect(xyz, generalized, eigenvalue)
            row.update(frequency_hz=np.sqrt(eigenvalue)/(2*pi),
                       effective_mass_xyz_kg=(mass_motion**2/generalized).tolist())
        rows.append(row)
    if not rows:
        raise ValueError("No positive verified eigenvalue for this load direction and restraint.")
    return dict(modes=rows, requested=count, computed=len(rows),
                **({} if buckling else dict(mounted_mass_kg=sum(m for _, _, m in equipment))))
