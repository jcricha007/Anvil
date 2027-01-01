"""Material substitution trials on an unchanged restrained linear tetrahedron kit."""
from math import comb
import numpy as np
from scipy import sparse
from pydantic import Field, FiniteFloat

from .models import Record
from .composite_laminates import ZoneSource, ply_stiffness
from .fitted_case import Setup, read_kit, source_cards
from .fitted_elasticity import blocks, gradients, wrench
from .fitted_mechanics import system, factor, expand, check_residual
from .helix_connections import Card


class Stack(Record):
    origin: ZoneSource
    e3_pa: FiniteFloat = Field(gt=0., le=1.e15)
    g13_pa: FiniteFloat = Field(gt=0., le=1.e15)
    g23_pa: FiniteFloat = Field(gt=0., le=1.e15)
    source: str = Field(min_length=1, max_length=256)


class Selection(Record):
    foundry: dict[str, dict] = Field(default_factory=dict, max_length=128)
    sections: dict[str, Stack] = Field(default_factory=dict, max_length=32)


def fraction(heights, level):
    """Simplex CDF via divided differences. Repeated knots use exact derivatives."""
    knots = np.sort(heights, axis=1)
    degree = knots.shape[1]-1
    y = np.maximum(level-knots, 0.)**degree
    for i in range(1, degree+1):
        dx = knots[:, :-i]-knots[:, i:]
        equal = abs(dx) <= 1.e-10
        y = (y[:, 1:]-y[:, :-1])/np.where(equal, 1., dx)
        if equal.any():
            dz = level-knots[:, :-i][equal]
            y[equal] = comb(degree, i)*np.where(dz > 0, dz**(degree-i), 0.)
    return np.where(level >= knots[:, -1], 1., np.where(level <= knots[:, 0], 0., y[:, 0]))


def laminate(b, x, cells, stack, *, second=False):
    """Yield ply, local axes, constitutive matrix and first barycentric moments."""
    section = stack.origin.section
    frame = np.array([section.x, section.y, section.z])
    normal = frame[2]
    extent = x[b["start"]:b["end"]]@normal
    thickness = sum(p.thickness_m for p in section.plies)
    if not np.isclose(np.ptp(extent), thickness, rtol=.001, atol=1.e-9):
        raise ValueError("Member thickness or global fiber frame differs from the retained section.")
    if len(cells)*len(section.plies) > 2000000:
        raise ValueError("Select a smaller panel for layer integration.")
    heights = (x[cells]@normal-extent.min())/np.ptp(extent)
    # Integral of a barycentric coordinate equals 1/4 of the CDF with its knot duplicated.
    previous = np.zeros((len(cells), 4, 4)) if second else np.zeros_like(heights)
    level = 0.
    for p in section.plies:
        level += p.thickness_m/thickness
        if second:
            from .fitted_layer_moments import cut_moments
            cumulative = cut_moments(heights, level)
        else:
            cumulative = np.column_stack([fraction(np.column_stack((heights, col)), level)
                                          for col in heights.T])*.25
        weights = cumulative-previous
        previous = cumulative
        if not np.isfinite(weights).all() or weights.min() < -1.e-8:
            raise ValueError("Unresolved layer cuts. Align mesh layers to the stack.")
        angle = np.deg2rad(p.angle_deg)
        c, s = np.cos(angle), np.sin(angle)
        axes = np.array([[c, s, 0.], [-s, c, 0.], [0., 0., 1.]])@frame
        D = np.diag([0., 0., 0., stack.e3_pa, stack.g13_pa, stack.g23_pa])
        D[:3, :3] = ply_stiffness(section.materials[p.material])
        yield p, axes, D, np.maximum(weights, 0.)


def strain_matrix(g, axes):
    # local engineering strains 11, 22, 12, 33, 13, 23
    local = g@axes.T
    def term(i, j):
        return (local[:, :, i, None]*axes[j]).reshape(len(g), -1)
    return np.stack([term(0, 0), term(1, 1), term(0, 1)+term(1, 0),
                     term(2, 2), term(0, 2)+term(2, 0), term(1, 2)+term(2, 1)], axis=1)


def material_record(doc, original):
    from skyfall.foundry import Card as LibraryCard
    card = LibraryCard.from_document(doc)
    ref = card.ref.document()
    bound = (original.get("foundry") or {}).get("ref")
    if bound and bound != ref:
        raise ValueError("The selected FOUNDRY revision differs from the HELIX pin.")
    props = card.document["properties"]
    if not {"young_modulus", "poisson_ratio", "density"} <= props.keys():
        raise ValueError("Supply a FOUNDRY record with elastic modulus, Poisson ratio and density.")
    return Card(name=doc["label"], E_GPa=props["young_modulus"]["value"]*1.e-9,
                nu=props["poisson_ratio"]["value"], density_kg_m3=props["density"]["value"]), ref


def run(view, settings, progress, *, assess=None, quadratic_recovery=False):
    select = Selection.model_validate(settings)
    data = view["preview"]["data"]
    bodies = {b["name"]: b for b in data["bodies"]}
    names = select.foundry.keys() | select.sections.keys()
    if not names or not names <= bodies.keys() or select.foundry.keys() & select.sections.keys():
        raise ValueError("Assign each selected installed member exactly once by name.")
    x, t = view["x"], view["cells"]
    quadratic = t.shape[1] == 10
    if quadratic and assess and not quadratic_recovery:
        raise ValueError("Ply failure recovery requires C3D4. Quadratic substitutions cover stiffness and mass.")
    from .fitted_quadratic import MASS_WEIGHTS
    rule = MASS_WEIGHTS if quadratic else np.full(4, .25)
    cfg = Setup.model_validate(data["setup"])
    source = source_cards(read_kit(view["root"]/"kit"))
    acceleration = np.subtract(cfg.gravity, cfg.frame)
    f = view["applied"].copy()
    K, free = system(view)
    bindings = {}
    for name in sorted(names):
        progress("Applying material to "+name)
        b = bodies[name]
        ids = t[b["first"]:b["stop"]]
        old = view["operators"][0][name]
        card = stack = None
        if name in select.foundry:
            card, ref = material_record(select.foundry[name], source.get(name, {}))
            bindings[name] = dict(foundry=ref)
        else:
            stack = select.sections[name]
            section = stack.origin.section
            volume = gradients(x, ids[:, :4])[1].sum()
            h = sum(p.thickness_m for p in section.plies)
            if not np.isclose(section.area_m2, volume/h, rtol=.01, atol=1.e-12):
                raise ValueError("Check planar member area against the selected COREWEAVE zone.")
            bindings[name] = dict(zone=section.zone_id, revision=section.schedule_revision,
                                  section=stack.origin.section_sha256)
        mass = 0.
        dist = np.zeros((b["end"]-b["start"], 2)) if stack and name in cfg.forces_n else None
        batch = 512 if quadratic else 6000
        for i in range(0, len(ids), batch):
            cells = ids[i:i+batch]
            grad, vol = gradients(x, cells[:, :4])
            weights = np.zeros_like(cells, dtype=float)
            if quadratic:
                from .fitted_layer_moments import update
                delta, weights = update(b, x, cells, grad, vol, old, card, stack)
            elif card:
                delta = -blocks(grad, vol, old)
                delta += blocks(grad, vol, card)
                weights[:] = .25*card.density_kg_m3
            else:
                delta = -blocks(grad, vol, old)
                for p, axes, D, fractions in laminate(b, x, cells, stack):
                    B = strain_matrix(grad, axes)
                    delta += (B.transpose(0, 2, 1)@D@B)*(vol*fractions.sum(1))[:, None, None]
                    weights += fractions*section.materials[p.material].density_kg_m3
            mass += float(vol@weights.sum(1))
            if dist is not None:
                np.add.at(dist[:, 0], cells-b["start"], vol[:, None]*weights)
                np.add.at(dist[:, 1], cells-b["start"], vol[:, None]*rule)
            change = vol[:, None]*(weights-rule*old.density_kg_m3)
            np.add.at(f, cells, change[:, :, None]*acceleration)
            width = 3*cells.shape[1]
            dof = (cells[:, :, None]*3+np.arange(3)).reshape(-1, width)
            K += sparse.coo_matrix((delta.ravel(), (np.repeat(dof, width), np.tile(dof, (1, width)).ravel())),
                                   shape=K.shape).tocsr()
        if dist is not None:
            dist /= dist.sum(axis=0)
            f[b["start"]:b["end"]] += np.outer(dist[:, 0]-dist[:, 1], cfg.forces_n[name])
        bindings[name]["mass_kg"] = mass
    rhs = np.pad(f.ravel(), (0, len(free)-f.size))
    z = expand(factor(K[free][:, free])(rhs[free]), free)
    error = check_residual(K@z, rhs, free)
    u = z[:f.size].reshape(x.shape)
    if assess:
        assess(view, select, u, bindings)
    motion = {name: float(np.linalg.norm(u[b["start"]:b["end"]], axis=1).max()*1000)
              for name, b in bodies.items()}
    return dict(bindings=bindings, motion_mm=motion, relative_residual=error,
                applied=wrench(x, f, cfg.origin_m))
