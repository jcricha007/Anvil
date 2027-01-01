"""Signed ply demands and fully reversed proportional fatigue screens."""
from math import isfinite
import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .models import Record
from .fitted_elasticity import gradients
from .fitted_sections import laminate, strain_matrix, run as substitute


class Limits(Record):
    name: str = Field(min_length=1, max_length=160)
    revision: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=256)
    condition: str = Field(min_length=1, max_length=160)
    xt_mpa: FiniteFloat = Field(gt=0.)
    xc_mpa: FiniteFloat = Field(gt=0.)
    yt_mpa: FiniteFloat = Field(gt=0.)
    yc_mpa: FiniteFloat = Field(gt=0.)
    s12_mpa: FiniteFloat = Field(gt=0.)
    f12_normalized: FiniteFloat | None = Field(default=None, gt=-1., lt=1.)


class Failure(Record):
    sections: dict = Field(min_length=1, max_length=32)
    limits: list[Limits] = Field(min_length=1, max_length=128)
    factor: FiniteFloat = Field(ge=1., le=100.)


def maximum(stress, limit, factor):
    """Keep components at one location. Positive values represent tension."""
    demand = abs(stress)*factor
    demand[:, 0] /= np.where(stress[:, 0] >= 0., limit.xt_mpa, limit.xc_mpa)
    demand[:, 1] /= np.where(stress[:, 1] >= 0., limit.yt_mpa, limit.yc_mpa)
    demand[:, 2] /= limit.s12_mpa
    i, j = np.unravel_index(demand.argmax(), demand.shape)
    mode = ("fiber", "matrix", "in-plane shear")[j]
    if j != 2:
        mode += " tension" if stress[i, j] >= 0 else " compression"
    value = float(demand[i, j])
    return int(i), dict(utilization=value, margin=1/value-1 if value else None, mode=mode,
                        stress_11_22_12_mpa=stress[i].tolist())


def interaction(stress, limit, factor):
    """Plane stress Tsai-Wu with a supplied normalized F12 and proportional loading."""
    a, b, shear = (stress*factor).T
    x = a/np.sqrt(limit.xt_mpa*limit.xc_mpa)
    y = b/np.sqrt(limit.yt_mpa*limit.yc_mpa)
    r = limit.f12_normalized
    q = (x+r*y)**2 + (1-r*r)*y*y + (shear/limit.s12_mpa)**2
    linear = a*(1/limit.xt_mpa-1/limit.xc_mpa)+b*(1/limit.yt_mpa-1/limit.yc_mpa)
    d = np.hypot(linear, 2*np.sqrt(q))
    usage = (d+linear)/2
    neg = linear < 0
    usage[neg] = 2*q[neg]/(d[neg]-linear[neg])
    if not np.isfinite(usage).all():
        raise ValueError("Nonfinite Tsai-Wu utilization.")
    i = int(usage.argmax())
    value = float(usage[i])
    return i, dict(utilization=value, margin=1/value-1 if value else None, mode="Tsai-Wu",
                   index=float(linear[i]+q[i]), stress_11_22_12_mpa=stress[i].tolist())


def vertices(h, low, high):
    """Barycentric vertices of each tetrahedron intersected by a planar ply."""
    from .solids import EDGES
    cell, corner = np.nonzero((h >= low) & (h <= high))
    eye = np.eye(4)
    ids, points = [cell], [eye[corner]]
    for cut in (low, high):
        for i,j in EDGES:
            k = np.flatnonzero((h[:,i]-cut)*(h[:,j]-cut) < 0)
            t = ((cut-h[k,i])/(h[k,j]-h[k,i]))[:,None]
            ids.append(k)
            points.append((1-t)*eye[i]+t*eye[j])
    return np.concatenate(ids), np.concatenate(points)


def recover(x, cells, u, b, stack):
    """For a straight C3D10, strain is affine and the failure gauges are convex."""
    from .solids import shape
    corners = cells[:,:4]
    grad = gradients(x, corners)[0]
    section = stack.origin.section
    extent = x[b["start"]:b["end"]]@np.asarray(section.z)
    heights = (x[corners]@np.asarray(section.z)-extent.min())/np.ptp(extent)
    thickness = sum(p.thickness_m for p in section.plies)
    top = 0.
    for ply, axes, D, weights in laminate(b, x, corners, stack):
        bottom, top = top, top+ply.thickness_m/thickness
        valid = np.flatnonzero(weights.sum(axis=1)>1.e-12)
        if not len(valid):
            continue
        if cells.shape[1] == 10:
            k, bary = vertices(heights[valid], bottom, top)
            ids = valid[k]
            # Evaluate strain at the four parent vertices then interpolate to each cut.
            deriv = np.stack([shape(p)[1] for p in np.eye(4)])
            g = deriv[None]@grad[valid,None,1:]
            B = strain_matrix(g.reshape(-1,10,3), axes).reshape(-1,4,6,30)
            values = np.einsum("nijk,nk->nij",B,u[cells[valid]].reshape(-1,30))
            strain = np.einsum("ni,nij->nj",bary,values[k])
        else:
            ids = valid
            bary = weights[ids]/weights[ids].sum(axis=1)[:,None]
            B = strain_matrix(grad[valid], axes)
            strain = np.einsum("nij,nj->ni", B, u[cells[valid]].reshape(-1, 12))
        yield ply, ids, bary, (strain@D.T)[:,:3]*1.e-6


def failure(view, settings, progress):
    request = Failure.model_validate(settings)
    cards = {(r.name, r.revision): r for r in request.limits}
    if len(cards) != len(request.limits):
        raise ValueError("Use one allowable set per material and revision.")
    criteria = {r.f12_normalized is not None for r in request.limits}
    if len(criteria) != 1:
        raise ValueError("Use one criterion across all plies. Supply every interaction or none.")
    criterion = interaction if True in criteria else maximum
    used = set()

    def assess(view, selection, u, bindings):
        x, t = view["x"], view["cells"]
        bodies = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
        for name, stack in selection.sections.items():
            b = bodies[name]
            records = {}
            section = stack.origin.section
            batch = 512 if t.shape[1]==10 else 6000
            for i in range(b["first"], b["stop"], batch):
                cells = t[i:min(i+batch,b["stop"])]
                for ply, ids, bary, stress in recover(x, cells, u, b, stack):
                    mat = section.materials[ply.material]
                    key = (mat.name, mat.revision)
                    if key not in cards:
                        raise ValueError(f"Missing limits for {mat.name} revision {mat.revision}.")
                    used.add(key)
                    j, item = criterion(stress, cards[key], request.factor)
                    prev = records.get(ply.ply_id)
                    if not prev or item["utilization"] > prev["utilization"]:
                        records[ply.ply_id] = dict(item, material=mat.name, revision=mat.revision,
                            cell=int(i+ids[j]), angle_deg=ply.angle_deg,
                            point_mm=(1000*(bary[j]@x[cells[ids[j],:4]])).tolist())
            if len(records) != len(section.plies):
                raise ValueError("At least one ply could not be sampled. Review the section mesh.")
            worst = max(records, key=lambda k: records[k]["utilization"])
            bindings[name].update(governing_ply=worst, utilization=records[worst]["utilization"], plies=records)

    result = substitute(view, dict(sections=request.sections), progress, assess=assess, quadratic_recovery=True)
    if used != set(cards):
        raise ValueError("Unused ply limits. Check material names and revisions.")
    return result


class Block(Record):
    amplitude_factor: FiniteFloat = Field(gt=0., le=1.e6)
    cycles: int = Field(gt=0, le=10**15, strict=True)


class Fatigue(Record):
    member: str = Field(min_length=1)
    material: str = Field(min_length=1)
    material_revision: str = Field(default="", max_length=128)
    source: str = Field(min_length=1, max_length=256)
    condition: str = Field(min_length=1, max_length=256)
    curve: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=2, max_length=128)
    lower_cycles: list[FiniteFloat] = Field(default_factory=list, max_length=128)
    blocks: list[Block] = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def ordered(self):
        a = np.asarray(self.curve)
        if np.min(a) <= 0 or not np.all(np.diff(a[:, 0]) > 0) or not np.all(np.diff(a[:, 1]) < 0):
            raise ValueError("Use increasing stress amplitudes in MPa and decreasing positive cycles.")
        if self.lower_cycles:
            low = np.asarray(self.lower_cycles)
            if (len(low)!=len(a) or np.any(low<=0) or np.any(low>a[:,1]) or np.any(np.diff(low)>=0)):
                raise ValueError("Use decreasing positive lower lives bounded by the nominal curve.")
        return self


def accumulation(reference_mpa, cfg):
    stress, lives = np.asarray(cfg.curve).T
    rows = []
    for block in cfg.blocks:
        amp = block.amplitude_factor*reference_mpa
        if not stress[0] <= amp <= stress[-1]:
            raise ValueError("Block outside the measured S-N range. Extrapolation is disabled.")
        life = float(np.exp(np.interp(np.log(amp), np.log(stress), np.log(lives))))
        damage = block.cycles/life
        if not isfinite(damage):
            raise ValueError("Invalid damage. Check the S-N values.")
        rows.append(dict(amplitude_mpa=amp, cycles=block.cycles, cycles_to_failure=life, damage=damage))
        if cfg.lower_cycles:
            low = float(np.exp(np.interp(np.log(amp),np.log(stress),np.log(cfg.lower_cycles))))
            rows[-1].update(lower_life=low, upper_damage=block.cycles/low)
    result = dict(damage=sum(r["damage"] for r in rows), blocks=rows)
    if cfg.lower_cycles:
        result.update(upper_damage=sum(r["upper_damage"] for r in rows))
    return result


def fatigue(view, settings, progress):
    p = Fatigue.model_validate(settings)
    bodies = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
    if p.member not in bodies or view["operators"][0][p.member].name != p.material:
        raise ValueError("Select the installed member and its exact isotropic material name.")
    from .fitted_identity import identities
    evidence = identities(view)["members"][p.member]
    if (p.material_revision or evidence["evidence"]) and p.material_revision != str(evidence["revision"]):
        raise ValueError("Supply the exact installed material revision for the fatigue curve.")
    b = bodies[p.member]
    stress = view["stress"][b["first"]:b["stop"]]
    cell = b["first"]+int(stress.argmax())
    reference = float(view["stress"][cell])*1.e-6
    return dict(member=p.member, cell=cell, reference_mpa=reference, stress_ratio=-1,
                **accumulation(reference, p))
