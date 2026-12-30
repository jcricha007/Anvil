"""Frictionless unilateral pin bearing as a separate installed-assembly trial.

The reviewed linear operator includes bilateral radial springs. Introduce
a slack per radial spring and bound it below by minus the radial clearance.
Eliminating the slack leaves exactly the compression-only penalty. Eliminating
the displacements instead allows a single sparse factorization per trial.
"""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu


def radial_operator(system, width):
    """Build R such that R@z is outward relative motion times sqrt(k)."""
    entries, bounds, sections = [], [], []
    column = system.shape[0]
    start = 0
    for bolt in system.bolts:
        aux = np.arange(bolt.core.shape[0])+column
        column += len(aux)
        if not hasattr(bolt, "radial"):  # Moving equipment keeps its original stiffness.
            continue
        if bolt.clearance_mm is None or not 0 <= bolt.clearance_mm < np.inf:
            raise ValueError("A recorded pin diameter and nonnegative radial clearance are required.")
        radial = bolt.radial
        weight = np.sqrt(np.einsum("ni,nij,nj->n", radial, bolt.blocks, radial))
        if not np.all(np.isfinite(weight) & (weight > 0)):
            raise ValueError("Invalid radial spring stiffness.")
        projection = np.einsum("ni,nij->nj", radial, bolt.modes)
        values = np.column_stack((radial, -projection))*weight[:, None]
        indices = np.column_stack((3*bolt.nodes[:, None]+np.arange(3),
                                   np.broadcast_to(aux, projection.shape)))
        entries.append(sparse.csr_matrix((values.ravel(), indices.ravel(),
            np.arange(0, values.size+1, values.shape[1])), shape=(len(weight), width)))
        bounds.append(-.001*bolt.clearance_mm*weight)
        sections.append((bolt, slice(start, start+len(weight)), weight))
        start += len(weight)
    if not entries or column != width:
        raise ValueError("Select distributed bearing on a drilled joint first.")
    return sparse.vstack(entries, format="csr"), np.concatenate(bounds), sections


def _project(offset, lower, Q):
    """Solve a convex piecewise quadratic on the current compliance subspace."""
    if Q.shape[1] == 0:
        return np.maximum(offset, lower)
    a = np.zeros(Q.shape[1])
    eye = np.eye(len(a))
    for _ in range(120):
        value = offset+Q@a
        slack = np.maximum(value, lower)
        gradient = a-Q.T@slack
        if np.linalg.norm(gradient) <= 1.e-12*max(1., np.linalg.norm(a)):
            return slack
        free = Q[value > lower]
        # Open gaps allow rigid drift. Regularize the search direction only.
        eig, vec = np.linalg.eigh(eye-free.T@free)
        direction = -vec@((vec.T@gradient)/np.maximum(eig, 1.e-10))
        ray = Q@direction

        def slope(t):
            return (a+t*direction)@direction-np.maximum(value+t*ray, lower)@ray

        if slope(1.) <= 0.:
            a += direction
        else:
            lo, hi = 0., 1.
            for _ in range(52):
                t = (lo+hi)*.5
                if slope(t) < 0.:
                    lo = t
                else:
                    hi = t
            a += hi*direction
    raise ValueError("The reduced bearing trial did not equilibrate.")


def _slacks(B, inverse, load, lower, progress):
    """Grow a projection of D = B A^-1 B.T, one exact response at a time.

    With D approximated by Q Q.T the slack obeys y=max(offset+Q a,lower)
    and a=Q.T y. Test against the actual unprojected response each time.
    No dense structural compliance matrix is formed.
    """
    offset = B@inverse(load)
    Q = np.empty((len(offset), 0))
    V = np.empty_like(Q)
    scale = np.linalg.norm(load)
    for step in range(1, 161):
        y = _project(offset, lower, Q)
        # Q = D V and V.T Q = I. Project *before* the solve so a small
        # correction is not lost to cancellation against rigid pin motion.
        v = y-V@(Q.T@y)
        direction = B@inverse(B.T@v)
        mismatch = y-np.maximum(offset+Q@(Q.T@y)+direction, lower)
        error = np.linalg.norm(B.T@mismatch)/scale
        if step == 1 or step % 5 == 0:
            progress(f"Contact step {step}   projected force residual {error:.4g}")
        if error <= 1.e-7:
            return y, step
        for _ in range(2):
            coeff = V.T@direction
            direction -= Q@coeff
            v -= V@coeff
        norm2 = float(v@direction)
        if not norm2 > 0. or not np.isfinite(norm2):
            break
        Q = np.column_stack((Q, direction/np.sqrt(norm2)))
        V = np.column_stack((V, v/np.sqrt(norm2)))
    raise ValueError(f"Contact did not equilibrate (force error {error:.3g}). Check restraint and gaps.")


def solve(system, force, fixed, progress=lambda *_: None):
    if not len(fixed) or not getattr(system, "bolts", None):
        raise ValueError("This comparison requires restrained, distributed bearing.")
    if len(force) > 260000:
        raise ValueError("Use a smaller contact study (up to 260,000 structural nodes).")
    upper = system.upper()
    R, lower, sections = radial_operator(system, upper.shape[0])
    full = upper+upper.T-sparse.diags(upper.diagonal())
    del upper
    rhs = np.pad(force.ravel(), (0, full.shape[0]-force.size))
    mask = np.ones(len(rhs), dtype=bool)
    mask[(3*fixed[:, None]+np.arange(3)).ravel()] = False
    A = full[mask][:, mask].tocsc()
    B = R[:, mask]
    load = rhs[mask]
    if not np.any(load) or np.any(A.diagonal() <= 0):
        raise ValueError("Contact requires a loaded and restrained assembly.")
    scale = A.diagonal()**-.5
    S = sparse.diags(scale)
    try:
        lu = splu((S@A@S).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.,
                  options={"SymmetricMode": True})
    except RuntimeError as exc:
        raise ValueError("Singular contact reference. Check supports and fasteners.") from exc
    if not np.all(lu.U.diagonal() > 0.):
        raise ValueError("Nonpositive contact reference stiffness.")
    del A, S

    def inverse(f):
        return scale*lu.solve(scale*f)

    slack, steps = _slacks(B, inverse, load, lower, progress)
    z = np.zeros(len(rhs))
    z[mask] = inverse(load+B.T@slack)
    # Evaluate the actual gap law, independently of the optimizer's slacks.
    radial = R@z
    contact = np.minimum(radial-lower, 0.)
    restoring = full@z-R.T@(radial-contact)
    residual = restoring-rhs
    error = float(np.linalg.norm(residual[mask])/np.linalg.norm(load))
    if (not np.isfinite(z).all() or not error <= 1.e-5 or
            not z@rhs > 0 or not np.isfinite(restoring).all()):
        raise ValueError(f"Contact did not equilibrate (relative residual {error:.3g}). Check restraint and gaps.")
    rows = []
    for bolt, sl, root_k in sections:
        pressure = -contact[sl]*root_k/bolt.area
        sides = {}
        for name, member in bolt.members.items():
            cut = slice(member["first"], member["first"]+member["count"])
            p, area = pressure[cut], bolt.area[cut]
            sides[name] = dict(active_area_fraction=float(area[p > 0].sum()/area.sum()),
                               peak_pressure_pa=float(p.max()),
                               radial_force_n=((area*p)@bolt.radial[cut]).tolist())
        rows.append(dict(label=bolt.label, clearance_mm=bolt.clearance_mm, members=sides))
    reaction = residual[:force.size].reshape(-1, 3)
    reaction[mask[:force.size:3]] = 0.
    return z[:force.size].reshape(-1, 3), reaction, dict(relative_residual=error,
        iterations=steps, fasteners=rows)


def trial(view, progress=print, *, collect=None):
    from .fitted_elasticity import tangent, wrench
    from .fitted_verification import element_fields
    from .fitted_case import Setup
    data = view["preview"]["data"]
    cfg = Setup.model_validate(data["setup"])
    if not cfg.distributed_bearing or cfg.free_flight:
        raise ValueError("Reopen a restrained, solved assembly with distributed bearing.")
    x, cells = view["x"], view["cells"]
    cards, links, stiffness = view["operators"]
    progress("Checking unilateral radial clearance with axial retention")
    matrix = tangent(x, cells, data["bodies"], cards, links, stiffness)
    load = view["applied"]
    u, reaction, report = solve(matrix, load, view["fixed"], progress)
    total = load+reaction
    norm = np.linalg.norm(load, axis=1).sum()
    force = float(np.linalg.norm(total.sum(axis=0))/norm)
    moment = float(np.linalg.norm(np.cross(x-cfg.origin_m, total).sum(axis=0))/
                   (norm*np.linalg.norm(np.ptp(x, axis=0))))
    if not (force <= 1.e-5 and moment <= 1.e-5):
        raise ValueError("Contact trial failed support force or moment balance.")
    peak = {}
    field = np.empty(len(cells)) if collect is not None else None
    for b in data["bodies"]:
        n = b["name"]
        peak[n] = 0.
        for i in range(b["first"], b["stop"], 16000):
            ids = cells[i:min(i+16000, b["stop"])]
            vm = element_fields(x[ids], u[ids], cards[n])[-1]
            if not np.isfinite(vm).all():
                raise ValueError("Nonfinite stress in contact trial.")
            peak[n] = max(peak[n], float(vm.max()))
            if field is not None:
                field[i:i+len(vm)] = vm
    if collect is not None:
        collect(dict(view, u=u, stress=field))
    return dict(report, reaction=wrench(x, reaction, cfg.origin_m), force_error=force,
                moment_error=moment, peak_pa=peak, max_displacement_m=float(np.linalg.norm(u, axis=1).max()))


def describe(result, baseline):
    lines = ["", "Clearance contact trial    restrained assembly    frictionless radial compression",
             "Axial retention is linear. The original linear study and viewport are unchanged.",
             f'Iterations {result["iterations"]}    free residual {result["relative_residual"]:.3g}    '
             f'force {result["force_error"]:.3g}    moment {result["moment_error"]:.3g}',
             f'Maximum displacement [mm]    linear {1000*baseline["max_displacement_m"]:.6g}    '
             f'contact {1000*result["max_displacement_m"]:.6g}',
             "Joint / member    |    radial gap [mm]    |    active area    |    peak pressure [MPa]"]
    for bolt in result["fasteners"]:
        for name, row in bolt["members"].items():
            lines.append(f'{bolt["label"]} / {name}    {bolt["clearance_mm"]:.5g}    '
                         f'{row["active_area_fraction"]:.2%}    {row["peak_pressure_pa"]*1.e-6:.6g}')
    lines.append("Member    |    linear peak [MPa]    |    contact peak [MPa]")
    for name, peak in result["peak_pa"].items():
        linear = baseline["members"][name]["peak_von_mises_pa"]
        lines.append(f'{name}    {linear*1.e-6:.6g}    {peak*1.e-6:.6g}')
    return "\n".join(lines)
