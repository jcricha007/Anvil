"""SI conduction and incremental thermal stress on the installed structural mesh."""
from typing import Annotated

import numpy as np
from pydantic import Field, FiniteFloat
from scipy import sparse

from .fitted_elasticity import gradients, lame, wrench
from .fitted_mechanics import system, factor, expand, check_residual
from .fitted_modes import mass_kernel
from .fitted_quadratic import derivatives
from .models import Record
from .solids import GAUSS, shape

Positive = Annotated[FiniteFloat, Field(gt=0)]


class ThermalCard(Record):
    material: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=256)
    conductivity_w_mk: Positive
    heat_capacity_j_kgk: Positive
    expansion_per_k: FiniteFloat = Field(ge=-.01, le=.01)


class Case(Record):
    reference_k: Positive
    sink_k: dict[str, Positive] = Field(min_length=1)
    heat_w: dict[str, FiniteFloat]
    conductance_w_k: dict[str, Positive]
    properties: dict[str, ThermalCard]
    steps: int = Field(strict=True, ge=0, le=240)
    step_s: Positive


def _gradient(points, cells):
    if cells.shape[1] == 10:
        return derivatives(points[cells[:, :4]])
    g, volume = gradients(points, cells)
    return g[:, None], volume


def _conduction(view, case, fields=None):
    data = view["preview"]["data"]
    bodies = data["bodies"]
    cards, links, _ = view["operators"]
    if not sparse.issparse(links):
        raise ValueError("Use fixed spring connections without floating pins or moving mounts.")
    names = set(cards)
    if set(case.properties) != names or not (case.sink_k.keys() | case.heat_w.keys()) <= names:
        raise ValueError("Define thermal properties for each member and use known source and sink members.")
    groups = data["audit"]["connectors"]
    if (len(groups) != len(case.conductance_w_k)
            or set(case.conductance_w_k) != {g["label"] for g in groups}):
        raise ValueError("Provide one independent thermal conductance for every connector.")
    # Total joint conductance is supplied in W/K. Use the mechanical site fractions only.
    weights = np.empty(links.shape[0])
    for joint in groups:
        sl = slice(joint["first"], joint["first"]+joint["count"])
        values = view["operators"][2][sl]
        weights[sl] = case.conductance_w_k[joint["label"]]*values/values.sum()
    x, t = view["x"], view["cells"]
    n = len(x)
    h = links.T@sparse.diags(weights)@links
    capacity = sparse.csr_matrix((n, n))
    kernel = mass_kernel(t.shape[1])
    q = np.zeros(n)
    sink = np.zeros(n)
    for b in bodies:
        name = b["name"]
        prop = case.properties[name]
        if prop.material != cards[name].name or not prop.source.strip():
            raise ValueError("Match the installed material and provide a thermal property source.")
        target = slice(b["start"], b["end"])
        sink[target] = case.sink_k.get(name, 0.)
        for i in range(b["first"], b["stop"], 4096):
            cells = t[i:min(b["stop"], i+4096)]
            g, vol = _gradient(x, cells)
            width = cells.shape[1]
            index = (np.repeat(cells, width), np.tile(cells, (1, width)).ravel())
            grad = (g@g.swapaxes(-1, -2)).mean(axis=1)
            conductivity, cp = prop.conductivity_w_mk, prop.heat_capacity_j_kgk
            if fields is not None:
                from .fitted_environment import coefficients
                conductivity, cp = coefficients(case, name, *fields, cells, kernel)
            conduction = conductivity*grad*vol[:, None, None]
            mass = vol*cards[name].density_kg_m3
            local = (cp*mass)[:, None, None]*kernel
            capacity += sparse.coo_matrix((local.ravel(), index), shape=(n, n)).tocsr()
            h += sparse.coo_matrix((conduction.ravel(), index), shape=(n, n)).tocsr()
            np.add.at(q, cells, vol[:, None]*kernel.sum(axis=1))
        q[target] *= case.heat_w.get(name, 0.)/q[target].sum()
    return h.tocsr(), capacity, q, sink, weights


def _joint_flux(view, temp, weights):
    delta = view["operators"][1]@(temp-temp[0])
    result = {}
    for joint in view["preview"]["data"]["audit"]["connectors"]:
        sl = slice(joint["first"], joint["first"]+joint["count"])
        power = float(weights[sl]@delta[sl])
        result[joint["label"]] = dict(a=joint["a"], b=joint["b"], a_to_b_w=power,
                                       weighted_jump_k=power/float(weights[sl].sum()))
    return result


def _temperatures(h, capacity, q, sink, case):
    """Initial free field at reference. Prescribed sinks already held at t=0."""
    free = sink == 0
    t = np.where(free, case.reference_k, sink)
    inertia = capacity/case.step_s if case.steps else sparse.csr_matrix(h.shape)
    matrix = (h+inertia).tocsr()
    inverse = factor(matrix[free][:, free]) if free.any() else None
    for step in range(1, max(1, case.steps)+1):
        old = t.copy()
        # Solve for the increment to retain precision near the reference temperature.
        if inverse is not None:
            t[free] += inverse((q-h@(old-case.reference_k))[free])
        stored = inertia@(t-old)
        residual = h@(t-case.reference_k)+stored-q
        rejected = -float(residual[~free].sum())
        balance = float(q.sum()-stored.sum()-rejected)
        tolerance = 1.e-7*max(1., abs(q).sum(), abs(stored).sum(), abs(residual[~free]).sum())
        if (not np.isfinite(t).all() or t.min() <= 0 or not np.isfinite(residual).all()
                or abs(balance) > tolerance or np.linalg.norm(residual[free]) > tolerance):
            raise ValueError("Thermal balance or absolute temperature failed. Review mesh and time step.")
        yield t, dict(time_s=step*case.step_s if case.steps else None, min_k=float(t.min()),
                      max_k=float(t.max()), stored_w=float(stored.sum()), rejected_w=rejected,
                      input_w=float(q.sum()), closure_w=balance)


def _expansion(view, case, temp, K, free, solve, *, thermal_strain=None):
    x, t = view["x"], view["cells"]
    bodies = view["preview"]["data"]["bodies"]
    cards = view["operators"][0]
    quadratic = t.shape[1] == 10
    # Shape temperature times shape gradient is cubic in a straight quadratic tetrahedron.
    rule = [(-.8, np.full(4, .25))]+[(.45, p) for p in np.eye(4)/3+1/6]
    f = np.zeros_like(x)
    for b in bodies:
        name = b["name"]
        lam, mu = lame(cards[name])
        scale = (3*lam+2*mu)*(case.properties[name].expansion_per_k if thermal_strain is None else 1.)
        for i in range(b["first"], b["stop"], 4096):
            ids = t[i:min(b["stop"], i+4096)]
            linear, v = gradients(x, ids[:, :4])
            delta = temp[ids]-case.reference_k if thermal_strain is None else thermal_strain[ids]
            if quadratic:
                load = np.zeros((len(ids), 10, 3))
                for weight, p in rule:
                    values, derivative = shape(p)
                    load += weight*(delta@values)[:, None, None]*(derivative@linear[:, 1:])
            else:
                load = delta.mean(axis=1)[:, None, None]*linear
            np.add.at(f, ids, (scale*v)[:, None, None]*load)
    rhs = f.ravel()
    z = expand(solve(rhs[free]), free)
    internal = K@z
    check_residual(internal, rhs, free)
    residual = internal-rhs
    residual[free] = 0.
    u = z.reshape(x.shape)
    result = {}
    values = np.stack([shape(p)[0] for p in GAUSS]) if quadratic else np.full((1, 4), .25)
    for b in bodies:
        name = b["name"]
        lam, mu = lame(cards[name])
        scale = (3*lam+2*mu)*(case.properties[name].expansion_per_k if thermal_strain is None else 1.)
        maximum, minimum, peak = -np.inf, np.inf, 0.
        for i in range(b["first"], b["stop"], 4096):
            ids = t[i:min(b["stop"], i+4096)]
            g, _ = _gradient(x, ids)
            grad = u[ids].transpose(0, 2, 1)[:, None]@g
            delta = temp[ids]-case.reference_k if thermal_strain is None else thermal_strain[ids]
            pressure = lam*np.trace(grad, axis1=2, axis2=3)-scale*(delta@values.T)
            sigma = mu*(grad+grad.swapaxes(-1, -2))+pressure[:, :, None, None]*np.eye(3)
            principal = np.linalg.eigvalsh(sigma)
            maximum = max(maximum, float(principal.max()))
            minimum = min(minimum, float(principal.min()))
            vm = np.linalg.norm(principal-principal.mean(axis=2, keepdims=True), axis=2)*np.sqrt(1.5)
            peak = max(peak, float(vm.max()))
        sl = slice(b["start"], b["end"])
        result[name] = dict(min_k=float(temp[sl].min()), max_k=float(temp[sl].max()),
                            motion_mm=float(np.linalg.norm(u[sl], axis=1).max()*1000),
                            min_principal_pa=minimum, max_principal_pa=maximum, peak_vm_pa=peak)
    origin = view["preview"]["data"]["setup"]["origin_m"]
    return result, wrench(x, residual.reshape(x.shape), origin)


def run(view, settings, progress):
    case = Case.model_validate(settings)
    progress("Assembling member heat capacities and thermal contacts")
    h, c, q, sinks, weights = _conduction(view, case)
    K, free = system(view)
    solve = factor(K[free][:, free])
    history = []
    for t, row in _temperatures(h, c, q, sinks, case):
        progress("Recovering incremental thermal stress")
        members, reaction = _expansion(view, case, t, K, free, solve)
        name = max(members, key=lambda k: members[k]["peak_vm_pa"])
        history.append(dict(**row, peak_member=name, peak_vm_pa=members[name]["peak_vm_pa"]))
    return dict(integration="backward Euler" if case.steps else "steady", history=history,
                final_joints=_joint_flux(view, t, weights),
                final_members=members, final_reaction=reaction, governing=max(history, key=lambda r: r["peak_vm_pa"]))
