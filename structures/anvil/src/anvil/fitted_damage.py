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


def failure(view, settings, progress):
    request = Failure.model_validate(settings)
    cards = {(r.name, r.revision): r for r in request.limits}
    if len(cards) != len(request.limits):
        raise ValueError("Use one allowable set per material and revision.")
    used = set()

    def assess(view, selection, u, bindings):
        x, t = view["x"], view["cells"]
        bodies = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
        for name, stack in selection.sections.items():
            b = bodies[name]
            records = {}
            section = stack.origin.section
            for i in range(b["first"], b["stop"], 6000):
                cells = t[i:min(i+6000, b["stop"])]
                grad = gradients(x, cells)[0]
                for ply, axes, D, weights in laminate(b, x, cells, stack):
                    mat = section.materials[ply.material]
                    key = (mat.name, mat.revision)
                    if key not in cards:
                        raise ValueError(f"Missing limits for {mat.name} revision {mat.revision}.")
                    used.add(key)
                    valid = weights.sum(axis=1) > 1.e-12
                    if not valid.any():
                        continue
                    B = strain_matrix(grad[valid], axes)
                    strain = np.einsum("nij,nj->ni", B, u[cells[valid]].reshape(-1, 12))
                    stress = (strain@D.T)[:, :3]*1.e-6
                    j, item = maximum(stress, cards[key], request.factor)
                    prev = records.get(ply.ply_id)
                    if not prev or item["utilization"] > prev["utilization"]:
                        records[ply.ply_id] = dict(item, material=mat.name, revision=mat.revision,
                            cell=int(i+np.flatnonzero(valid)[j]), angle_deg=ply.angle_deg)
            if len(records) != len(section.plies):
                raise ValueError("At least one ply could not be sampled. Review the section mesh.")
            worst = max(records, key=lambda k: records[k]["utilization"])
            bindings[name].update(governing_ply=worst, utilization=records[worst]["utilization"], plies=records)

    result = substitute(view, dict(sections=request.sections), progress, assess=assess)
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
    blocks: list[Block] = Field(min_length=1, max_length=512)

    @model_validator(mode="after")
    def ordered(self):
        a = np.asarray(self.curve)
        if np.min(a) <= 0 or not np.all(np.diff(a[:, 0]) > 0) or not np.all(np.diff(a[:, 1]) < 0):
            raise ValueError("Use increasing stress amplitudes in MPa and decreasing positive cycles.")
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
    return dict(damage=sum(r["damage"] for r in rows), blocks=rows)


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
