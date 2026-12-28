"""Installed surface load patches and six-degree-of-freedom static inertia relief."""
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat
from scipy import sparse
from scipy.linalg import qr

from .models import Record

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Event(Record):
    kind: Literal["Propulsion", "Gear", "Hinge", "Launch", "Recovery", "Other"]
    part: str = Field(min_length=1, max_length=128)
    centre_mm: Vector
    radius_mm: FiniteFloat = Field(gt=0., le=1000.)
    force_n: Vector
    moment_nm: Vector = (0., 0., 0.)


def apply_events(setup, x, t, bodies, loads):
    from .fitted_equipment import patch_nodes
    from .fitted_pressure import boundary
    from .fitted_elasticity import wrench
    by_name = {b["name"]: b for b in bodies}
    result, cache = [], {}
    for item in setup.events:
        name = item.part
        if name not in by_name:
            raise ValueError("Unknown load destination "+name)
        if name not in cache:
            b = by_name[name]
            faces = boundary(t[b["first"]:b["stop"]])
            # Positive tributary areas preserve the geometric centroid for either order.
            p = x[faces[:, :3]]
            area = np.linalg.norm(np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0]), axis=1)/2.
            fractions = [1/3]*3 if faces.shape[1] == 3 else [1/12]*3+[1/4]*3
            nodes, ix = np.unique(faces.ravel(), return_inverse=True)
            cache[name] = nodes, np.bincount(ix, weights=(area[:, None]*fractions).ravel())
        nodes, weights = cache[name]
        ids = patch_nodes(x, nodes, item)
        if len(ids) < 3:
            raise ValueError(f"{item.kind} on {name} needs three or more surface nodes.")
        w = weights[np.searchsorted(nodes, ids)]
        w /= w.sum()
        centre = np.array(item.centre_mm)*.001
        arm = x[ids]-centre
        offset = w@arm
        d = arm-offset
        gram = d.T@(w[:, None]*d)
        j = np.trace(gram)*np.eye(3)-gram
        if not np.linalg.cond(j) < 1.e8:
            raise ValueError("Load patch cannot carry a couple on "+name)
        if not (any(item.force_n) or any(item.moment_nm)):
            raise ValueError("Specify a force or torque on "+name)
        omega = np.linalg.solve(j, item.moment_nm-np.cross(offset, item.force_n))
        forces = w[:, None]*(item.force_n+np.cross(omega, d))
        expected = np.asarray(item.moment_nm)+np.cross(centre-setup.origin_m, item.force_n)
        actual = wrench(x[ids], forces, setup.origin_m)
        if (not np.allclose(actual["force_n"], item.force_n, rtol=1.e-9, atol=1.e-9)
                or not np.allclose(actual["moment_nm"], expected, rtol=1.e-9, atol=1.e-9)):
            raise ValueError("Surface force or torque failed equilibrium on "+name)
        loads[ids] += forces
        result.append(dict(label=item.kind+" / "+name, nodes=len(ids), force_n=list(item.force_n),
                           moment_nm=expected.tolist()))
    return result


def integrals(x, t, bodies, cards):
    """Exact integrals of rho*N and rho*N*x for straight-sided tetrahedra."""
    from .fitted_elasticity import gradients
    from .solids import EDGES
    rule = (np.eye(4)+1.)/20.
    if t.shape[1] == 10:
        # Integrate the cubic products N_i * L_j in barycentric coordinates.
        corners = (np.eye(4)-1.)/60.
        edges = (1.+np.eye(4)[np.asarray(EDGES)].sum(axis=1))/30.
        rule = np.vstack((corners, edges))
    weights = np.zeros((len(x), 4))
    for body in bodies:
        for start in range(body["first"], body["stop"], 20000):
            cells = t[start:min(start+20000, body["stop"])]
            mass = gradients(x, cells[:, :4])[1]*cards[body["name"]].density_kg_m3
            xyz = x[cells[:, :4]]
            values = np.empty((len(cells), len(rule), 4))
            values[:, :, 0] = rule.sum(axis=1)
            values[:, :, 1:] = rule@xyz
            np.add.at(weights, cells.ravel(), (mass[:, None, None]*values).reshape(-1, 4))
    return weights[:, 0], weights[:, 1:]


def inertia(x, mass, first, equipment=()):
    """Compute mass, CG and inertia tensor including mounted point masses."""
    total = float(mass.sum()+sum(item["mass_kg"] for item in equipment))
    centre = first.sum(axis=0)
    for item in equipment:
        centre += item["mass_kg"]*np.asarray(item["cg_m"])
    centre /= total
    second = (x-centre).T@(first-mass[:, None]*centre)
    for item in equipment:
        d = item["cg_m"]-centre
        second += item["mass_kg"]*np.outer(d, d)
    tensor = np.trace(second)*np.eye(3)-(second+second.T)*.5
    if not np.isfinite(tensor).all() or np.linalg.eigvalsh(tensor)[0] <= 0 or np.linalg.cond(tensor) > 1.e10:
        raise ValueError("Inertia relief requires a well-conditioned spatial mass distribution.")
    return total, centre, tensor


def relieve(setup, kit, x, t, bodies, cards, force, sources):
    from .fitted_equipment import apply
    from .fitted_elasticity import wrench
    mass, first = integrals(x, t, bodies, cards)
    installed = sources.get("equipment", {}).get("applied", [])
    total, centre, tensor = inertia(x, mass, first, installed)
    original = wrench(x, force, centre)
    linear = np.asarray(original["force_n"])/total
    alpha = np.linalg.solve(tensor, original["moment_nm"])
    delta = -mass[:, None]*linear-np.cross(alpha, first-mass[:, None]*centre)
    if installed:
        apply(kit, setup, x, t, bodies, delta, override=lambda cg: -linear-np.cross(alpha, cg-centre))
    balanced = force+delta
    # Test residuals about the CG with a scale that tolerates cancellation.
    check = wrench(x, balanced, centre)
    scale = float(np.linalg.norm(force, axis=1).sum())
    length = float(np.linalg.norm(np.ptp(x, axis=0)))
    if (not np.isfinite(balanced).all() or np.linalg.norm(check["force_n"]) > 1.e-9*scale or
            np.linalg.norm(check["moment_nm"]) > 1.e-9*scale*length):
        raise ValueError("Inertial relief failed force or moment balance.")
    if np.linalg.norm(balanced, axis=1).sum() <= 1.e-10*scale:
        raise ValueError("No deforming load remains after inertia relief.")
    sources["relief"] = dict(cg_m=centre.tolist(), mass_kg=total, inertia_kg_m2=tensor.tolist(),
                             acceleration_m_s2=linear.tolist(), angular_rad_s2=alpha.tolist(),
                             residual_about_cg=check, original_about_cg=original,
                             **wrench(x, delta, setup.origin_m))
    return balanced


def free_solve(matrix, force, x, cells, bodies, cards):
    """Remove exactly six independent coordinates, then remove rigid motion in the structural mass metric."""
    import os
    from .fitted_elasticity import solve_sparse
    from .fitted_direct import solve_upper
    native = os.environ.get("ANVIL_MKL_RT")
    if not native and len(x) > 260000:
        raise ValueError("Select a trusted oneMKL runtime for this free-flight mesh.")
    upper = matrix.upper() if hasattr(matrix, "upper") else sparse.triu(matrix, format="csr")
    rhs = np.pad(force.ravel(), (0, upper.shape[0]-force.size))
    r = x-x.mean(axis=0)
    i = int(np.linalg.norm(r, axis=1).argmax())
    d = x-x[i]
    j = int(np.linalg.norm(d, axis=1).argmax())
    k = int(np.linalg.norm(np.cross(d, d[j]), axis=1).argmax())
    anchors = np.array([i, j, k])
    modes = np.empty((3, 3, 6))
    modes[:, :, :3] = np.eye(3)
    for axis, unit in enumerate(np.eye(3), 3):
        modes[:, :, axis] = np.cross(unit, d[anchors]/np.linalg.norm(d[j]))
    _, R, pivot = qr(modes.reshape(9, 6).T, pivoting=True)
    if np.min(np.abs(R.diagonal())) < 1.e-8:
        raise ValueError("Cannot establish an independent rigid-body reference.")
    mask = np.ones(len(rhs), dtype=bool)
    mask[(3*anchors[:, None]+np.arange(3)).ravel()[pivot[:6]]] = False
    if native:
        solution = np.zeros_like(rhs)
        solution[mask] = solve_upper(upper[mask][:, mask], rhs[mask], native)
    else:
        full = upper+upper.T-sparse.diags(upper.diagonal())
        solution = solve_sparse(full, rhs, mask)
    u = solution[:force.size].reshape(-1, 3)
    mass, first = integrals(x, cells, bodies, cards)
    total, centre, tensor = inertia(x, mass, first)
    translation = mass@u/total
    rotation = np.linalg.solve(tensor, np.cross(first-mass[:, None]*centre, u).sum(axis=0))
    return u-translation-np.cross(rotation, x-centre)


def verify_reference(x, cells, bodies, cards, u):
    """A free displacement must replay in the same structural mass frame."""
    mass, first = integrals(x, cells, bodies, cards)
    total, centre, tensor = inertia(x, mass, first)
    offset = mass@u/total
    spin = np.linalg.solve(tensor, np.cross(first-mass[:, None]*centre, u).sum(axis=0))
    scale = max(1.e-12, float(np.linalg.norm(u, axis=1).max()))
    if np.linalg.norm(offset)+np.linalg.norm(spin)*np.linalg.norm(np.ptp(x, axis=0)) > 1.e-7*scale:
        raise ValueError("Unresolved rigid-body motion in the free-flight solution.")


def support_reactions(x, bodies, setup, reaction):
    from .fitted_elasticity import wrench
    spans = {b["name"]: b for b in bodies}
    assigned = np.zeros(len(x), dtype=bool)
    rows = []
    for support in setup.supports:
        b = spans[support.part]
        ids = np.arange(b["start"], b["end"])
        if support.centre_mm is not None:
            ids = ids[np.linalg.norm(x[ids]*1000-support.centre_mm, axis=1) <= support.radius_mm]
        if assigned[ids].any():
            raise ValueError("Overlapping supports do not have unique reactions.")
        assigned[ids] = True
        rows.append(dict(part=support.part, nodes=len(ids), **wrench(x[ids], reaction[ids], setup.origin_m)))
    return rows
