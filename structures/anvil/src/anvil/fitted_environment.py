"""Convection, diffuse radiation and temperature-dependent member properties."""
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from scipy import sparse

from .fitted_heat import Case, Positive, _conduction, _expansion, _joint_flux
from .fitted_mechanics import system, factor
from .fitted_pressure import boundary, normal
from .models import Record
from .solids import TRI_Q

SIGMA = 5.670374419e-8


class Surface(Record):
    member: str
    normal: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
    position_mm: FiniteFloat
    ambient_k: Positive
    film_w_m2k: FiniteFloat = Field(ge=0.)
    emissivity: FiniteFloat = Field(ge=0., le=1.)

    @model_validator(mode="after")
    def exchange(self):
        if not (self.emissivity or self.film_w_m2k):
            raise ValueError("Define convection or radiation on each selected plane.")
        return self


class Environment(Case):
    sink_k: dict[str, Positive]
    surfaces: list[Surface] = Field(min_length=1, max_length=32)
    curves: dict[str, list[tuple[Positive, Positive, Positive, FiniteFloat]]]

    @model_validator(mode="after")
    def inputs(self):
        for name, rows in self.curves.items():
            if (name not in self.properties or not 2 <= len(rows) <= 256 or
                    np.any(np.diff(np.asarray(rows)[:, 0]) <= 0.) or
                    any(abs(row[3]) > .01 for row in rows)):
                raise ValueError("Use ascending thermal data for an installed member.")
            if not rows[0][0] <= self.reference_k <= rows[-1][0]:
                raise ValueError("Thermal tables must include the reference temperature.")
        return self


def integral(rows, value, column):
    """Piecewise-linear integral from the first tabulated temperature."""
    a = np.asarray(rows)
    x, y = a[:, 0], a[:, column]
    value = np.asarray(value)
    if value.min() < x[0]-1.e-8 or value.max() > x[-1]+1.e-8:
        raise ValueError("Temperature outside the supplied property table. Extrapolation is disabled.")
    i = np.clip(np.searchsorted(x, value)-1, 0, len(x)-2)
    base = np.r_[0., np.cumsum(np.diff(x)*(y[1:]+y[:-1])*.5)]
    return base[i]+.5*(value-x[i])*(y[i]+np.interp(value, x, y))


def coefficients(case, name, temperature, old, cells, kernel):
    card = case.properties[name]
    if name not in case.curves:
        return card.conductivity_w_mk, card.heat_capacity_j_kgk
    table = np.asarray(case.curves[name])
    average = kernel.sum(axis=1)
    current, previous = temperature[cells]@average, old[cells]@average
    k = np.interp(current, table[:, 0], table[:, 1])
    energy = integral(table, current, 2)-integral(table, previous, 2)
    cp = np.interp(current, table[:, 0], table[:, 2])
    np.divide(energy, current-previous, out=cp, where=abs(current-previous) > 1.e-7)
    return k[:, None, None], cp


def strain(view, case, temperature):
    out = np.empty_like(temperature)
    for b in view["preview"]["data"]["bodies"]:
        name = b["name"]
        s = slice(b["start"], b["end"])
        if name in case.curves:
            table = case.curves[name]
            out[s] = integral(table, temperature[s], 3)-integral(table, case.reference_k, 3)
        else:
            out[s] = case.properties[name].expansion_per_k*(temperature[s]-case.reference_k)
    return out


def surfaces(view, case):
    x, cells = view["x"], view["cells"]
    members = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
    seen, result = set(), []
    for item in case.surfaces:
        if item.member not in members or item.member in case.sink_k:
            raise ValueError("Select a known member outside the fixed-temperature sinks.")
        b = members[item.member]
        faces = boundary(cells[b["first"]:b["stop"]])
        xyz = x[faces[:, :3]]
        normals, areas = normal(xyz)
        axis = "XYZ".index(item.normal[1])
        sign = 1 if item.normal[0] == "+" else -1
        hit = ((abs(xyz[:, :, axis]-item.position_mm*.001).max(axis=1) <= 1.e-9)
               & (normals[:, axis]*sign > 1.-1.e-9))
        faces, areas = faces[hit], areas[hit]
        keys = {tuple(sorted(f[:3])) for f in faces}
        if not keys or seen & keys:
            raise ValueError("No exposed plane matched, or the selected surface overlaps another entry.")
        seen.update(keys)
        weights, values = [], []
        for p, w in TRI_Q:
            p = np.asarray(p)
            values.append(np.r_[p*(2*p-1), 4*p*np.roll(p, -1)] if faces.shape[1] == 6 else p)
            weights.append(2*w)
        row = np.tile(np.asarray(values), (len(faces), 1))
        indices = np.repeat(faces, len(values), axis=0)
        N = sparse.csr_matrix((row.ravel(), indices.ravel(), np.arange(0, row.size+1, row.shape[1])),
                              shape=(len(row), len(x)))
        result.append((item, N, np.outer(areas, weights).ravel()))
    return result


def exchange(conditions, t):
    h = sparse.csr_matrix((len(t), len(t)))
    flux = np.zeros_like(t)
    rows = []
    for spec, N, area in conditions:
        wall = N@t
        if wall.min() <= 0:
            raise ValueError("Nonphysical wall temperature.")
        ambient = spec.ambient_k
        film = spec.film_w_m2k
        rad = SIGMA*spec.emissivity*(wall+ambient)*(wall**2+ambient**2)
        loss = area*(wall-ambient)
        flux += N.T@(loss*(film+rad))
        # Exact tangent for radiation, evaluated at each face quadrature point.
        h += N.T@sparse.diags(area*(film+4*SIGMA*spec.emissivity*wall**3))@N
        rows.append(dict(member=spec.member, normal=spec.normal, position_mm=spec.position_mm,
                         area_m2=float(area.sum()), convection_w=float(loss.sum()*film),
                         radiation_w=float(loss@rad)))
    return h, flux, rows


def solve(view, case, progress):
    conditions = surfaces(view, case)
    h, c, q, sink, weights = _conduction(view, case)
    free = sink == 0
    t = np.where(free, case.reference_k, sink)
    for step in range(1, max(1, case.steps)+1):
        old = t.copy()
        for it in range(1, 41):
            progress("Balancing member heat, convection and radiation")
            if case.curves:
                h, c, q, sink, weights = _conduction(view, case, (t, old))
            tangent, flux, rows = exchange(conditions, t)
            inertia = c/case.step_s if case.steps else sparse.csr_matrix(c.shape)
            storage = inertia@(t-old)
            residual = h@(t-case.reference_k)+storage+flux-q
            rejected = -float(residual[~free].sum())
            imbalance = float(q.sum()-storage.sum()-flux.sum()-rejected)
            tolerance = 1.e-9*max(1., abs(q).sum(), abs(flux).sum(), abs(storage).sum(),
                                   abs(residual[~free]).sum())
            if not np.isfinite(residual).all() or not np.isfinite(imbalance):
                raise ValueError("Nonfinite thermal balance.")
            if abs(imbalance) <= tolerance and np.linalg.norm(residual[free]) <= tolerance:
                break
            matrix = (h+inertia+tangent).tocsr()
            delta = factor(matrix[free][:, free])(-residual[free])
            t[free] += delta
            if not np.isfinite(t).all() or t.min() <= 0.:
                raise ValueError("Nonphysical temperature. Review sources and time step.")
        else:
            raise ValueError("Thermal iterations did not converge. Review inputs or refine the time step.")
        yield t.copy(), weights, rows, dict(time_s=step*case.step_s if case.steps else None,
            iterations=it, input_w=float(q.sum()), stored_w=float(storage.sum()), sinks_w=rejected,
            convection_w=sum(r["convection_w"] for r in rows), radiation_w=sum(r["radiation_w"] for r in rows),
            closure_w=imbalance, min_k=float(t.min()), max_k=float(t.max()))


def run(view, settings, progress):
    case = Environment.model_validate(settings)
    K, free = system(view)
    inverse = factor(K[free][:, free])
    history = []
    for t, weights, rows, entry in solve(view, case, progress):
        eps = strain(view, case, t)
        members, reaction = _expansion(view, case, t, K, free, inverse, thermal_strain=eps)
        name = max(members, key=lambda k: members[k]["peak_vm_pa"])
        history.append(dict(**entry, peak_member=name, peak_vm_pa=members[name]["peak_vm_pa"]))
    return dict(history=history, final_surfaces=rows, final_members=members,
                final_joints=_joint_flux(view, t, weights), final_reaction=reaction,
                governing=max(history, key=lambda row: row["peak_vm_pa"]))
