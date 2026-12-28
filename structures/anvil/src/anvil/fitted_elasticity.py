"""SI small-strain, isotropic displacement tetrahedra with translational connectors."""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu


def gradients(x, cells):
    edges = x[cells[:, 1:]]-x[cells[:, :1]]
    volume = np.linalg.det(edges)/6
    if not (len(volume) and np.isfinite(volume).all() and volume.min() > 0):
        raise ValueError("Invalid or inverted installed tetrahedron.")
    tail = np.linalg.inv(edges).transpose(0, 2, 1)
    return np.concatenate((-tail.sum(axis=1, keepdims=True), tail), axis=1), volume


def lame(card):
    nu = card.nu
    mu = card.E_GPa*1.e9/(2*(1+nu))
    return 2*mu*nu/(1-2*nu), mu


def blocks(grad, volume, card):
    lam, mu = lame(card)
    outer = np.einsum("eia,ejb->eiajb", grad, grad)
    local = lam*outer+mu*outer.transpose(0, 1, 4, 3, 2)
    dot = mu*(grad@grad.transpose(0, 2, 1))
    for j in range(3):
        local[:, :, j, :, j] += dot
    return local.reshape(-1, 12, 12)*volume[:, None, None]


def tangent(x, t, bodies, cards, links, stiffness):
    from .fitted_bearing import BearingSystem, split
    links, bolts = split(links)
    if bolts:
        return BearingSystem(tangent(x, t, bodies, cards, links, stiffness), bolts)
    if t.shape[1] == 10:
        from .fitted_quadratic import QuadraticSystem
        return QuadraticSystem(x, t, bodies, cards, links, stiffness)
    matrices = []
    for body in bodies:
        name = body["name"]
        size = 3*(body["end"]-body["start"])
        matrix = sparse.csr_matrix((size, size))
        for i in range(body["first"], body["stop"], 12000):
            cells = t[i:min(i+12000, body["stop"])]
            grad, vol = gradients(x, cells)
            dof = (3*(cells-body["start"])[:, :, None]+np.arange(3, dtype=np.int32)).reshape(-1, 12)
            local = blocks(grad, vol, cards[name])
            matrix += sparse.coo_matrix((local.ravel(), (np.repeat(dof, 12), np.tile(dof, (1, 12)).ravel())),
                                        shape=matrix.shape).tocsr()
        matrices.append(matrix)
    bond = links.T@sparse.diags(stiffness)@links
    return sparse.block_diag(matrices, format="csr")+sparse.kron(bond, sparse.eye(3), format="csr")


def solve(K, load, fixed):
    from .fitted_quadratic import QuadraticSystem
    from .fitted_bearing import BearingSystem
    if isinstance(K, (QuadraticSystem, BearingSystem)):
        return K.solve(load, fixed)
    free = np.ones(len(load), dtype=bool)
    free[fixed] = False
    mask = np.repeat(free, 3)
    return solve_sparse(K, load.ravel(), mask).reshape(-1, 3)


def solve_sparse(K, rhs, mask):
    f = rhs[mask]
    if not np.any(f):
        raise ValueError("No nonzero load on a free degree of freedom.")
    sub = K[mask][:, mask].tocsc()
    scale = 1./np.sqrt(sub.diagonal())
    D = sparse.diags(scale)
    try:
        factor = splu((D@sub@D).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.,
                      options=dict(SymmetricMode=True))
    except RuntimeError as exc:
        raise ValueError("Singular installed system. Check connections and supports.") from exc
    if (factor.U.diagonal() <= 0).any():
        raise ValueError("Nonpositive stiffness pivot. Check restraint of all parts.")
    u = np.zeros(K.shape[0])
    u[mask] = scale*factor.solve(scale*f)
    for _ in range(2):
        residual = f-(K@u)[mask]
        if np.linalg.norm(residual) <= np.linalg.norm(f)*1.e-9:
            break
        u[mask] += scale*factor.solve(scale*residual)
    return u


def wrench(x, force, origin):
    return dict(force_n=force.sum(axis=0).tolist(), moment_nm=np.cross(x-origin, force).sum(axis=0).tolist())


def body_forces(x, t, bodies, cards, setup, *, centres=None):
    result = np.zeros_like(x)
    masses = {}
    for body in bodies:
        name = body["name"]
        cells = t[body["first"]:body["stop"]]
        mass = gradients(x, cells[:, :4])[1]*cards[name].density_kg_m3
        masses[name] = float(mass.sum())
        if centres is not None:
            centres[name] = np.average(x[cells[:, :4]].mean(axis=1), axis=0, weights=mass)
        acc = np.subtract(setup.gravity, setup.frame)+np.asarray(setup.forces_n.get(name, (0.,)*3))/mass.sum()
        if t.shape[1] == 10:
            from .fitted_quadratic import MASS_WEIGHTS
            weights = (mass[:, None]*MASS_WEIGHTS).ravel()
        else:
            weights = np.repeat(mass/4, 4)
        np.add.at(result, cells.ravel(), weights[:, None]*acc)
    return result, masses


def check(x, t, bodies, cards, setup, links, strength, groups, fixed, K, load, u):
    if (u.shape != x.shape or not np.isfinite(u).all() or np.any(u[fixed])
            or not np.any(load) or np.sum(load*u) <= 0):
        raise ValueError("Invalid structural solution or support motion.")
    residual = (K@u.ravel()).reshape(-1, 3)-load
    reaction = np.zeros_like(load)
    reaction[fixed] = residual[fixed]
    residual[fixed] = 0.
    force = load+reaction
    scale = np.linalg.norm(load, axis=1).sum()
    balance = dict(free=float(np.linalg.norm(residual)/np.linalg.norm(load)),
                   force=float(np.linalg.norm(force.sum(axis=0))/scale),
                   moment=float(np.linalg.norm(np.cross(x-setup.origin_m, force).sum(axis=0))/
                                (scale*np.linalg.norm(np.ptp(x, axis=0)))))
    if not max(balance.values()) <= 1.e-5 or not np.isfinite(list(balance.values())).all():
        raise ValueError(f"Structural equilibrium failed {balance}.")
    stress = np.empty(len(t))
    displacement = np.linalg.norm(u, axis=1)
    per_part = {}
    from .fitted_bearing import split
    links, bolts = split(links)
    gap = links@u
    transfer = strength[:, None]*gap
    interface = -(links.T@transfer)
    for bolt in bolts:
        interface[bolt.nodes] -= bolt.response(u)[1]
    for body in bodies:
        name = body["name"]
        lam, mu = lame(cards[name])
        sl = slice(body["start"], body["end"])
        sub = slice(body["first"], body["stop"])
        cells = t[sub]
        if t.shape[1] == 10:
            from .fitted_quadratic import integrate
            stress[sub], volume = integrate(x, cells, u, cards[name])
        else:
            grad, volume = gradients(x, cells)
            du = np.einsum("eia,eib->eab", u[cells], grad)
            strain = (du+du.transpose(0, 2, 1))*.5
            sigma = (2*mu*strain+lam*np.trace(strain, axis1=1, axis2=2)[:, None, None]*np.eye(3))
            dev = sigma-np.trace(sigma, axis1=1, axis2=2)[:, None, None]*np.eye(3)/3
            stress[sub] = np.sqrt(1.5*np.sum(dev**2, axis=(1, 2)))
        per_part[name] = dict(max_displacement_m=float(displacement[sl].max()),
            peak_von_mises_pa=float(stress[sub].max()), mass_kg=float(volume.sum()*cards[name].density_kg_m3),
            applied=wrench(x[sl], load[sl], setup.origin_m), reaction=wrench(x[sl], reaction[sl], setup.origin_m),
            connectors=wrench(x[sl], interface[sl], setup.origin_m))
    from .fitted_interfaces import ElasticMount, bore_screen
    connections = []
    for group in groups:
        if group["kind"] == "bearing":
            sides, peak = bolts[group["bolt"]].report(u)
            connections.append(dict(label=group["label"], kind="bearing", a=group["a"], b=group["b"],
                                    force_on_a_n=sides[group["a"]]["force_n"], peak_slip_m=peak, members=sides))
            if setup.interfaces:
                connections[-1]["bore_review"] = bore_screen(bolts[group["bolt"]], u, sides, setup.interfaces)
            continue
        section = slice(group["first"], group["first"]+group["count"])
        connections.append(dict(label=group["label"], kind=group["kind"], a=group["a"], b=group["b"],
                         force_on_a_n=(-transfer[section].sum(axis=0)).tolist(),
                         peak_slip_m=float(np.linalg.norm(gap[section], axis=1).max())))
        if "area_m2" in group:
            # Each spring represents area proportional to its stiffness.
            connections[-1]["peak_bond_traction_pa"] = (
                connections[-1]["peak_slip_m"]*group["stiffness_n_m"]/group["area_m2"])
    extra = {}
    if setup.resolve_supports:
        from .fitted_conditions import support_reactions
        extra["supports"] = support_reactions(x, bodies, setup, reaction)
    if setup.interfaces and setup.interfaces.flexible_mounts:
        extra["mount_reactions"] = [b.reactions(x, u, setup.origin_m) for b in bolts if isinstance(b, ElasticMount)]
    return dict(**extra, applied=wrench(x, load, setup.origin_m), reaction=wrench(x, reaction, setup.origin_m),
                relative_errors=balance, parts=per_part, connections=connections,
                max_displacement_m=float(displacement.max()), strain_energy_j=float((u*load).sum()/2)), stress
