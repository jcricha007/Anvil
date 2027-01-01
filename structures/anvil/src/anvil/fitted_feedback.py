"""Small-displacement, quasi-static feedback on one reviewed installed WHISPER wall."""
import numpy as np
from pydantic import Field, FiniteFloat
from scipy import sparse

from .fitted_case import Setup, digest
from .fitted_elasticity import wrench
from .fitted_flight import packets
from .fitted_mechanics import system, factor, expand, check_residual
from .fitted_pressure import transfer
from .general_fsi import GeneralFSISettings, iterate
from .models import Record


class Trial(Record):
    decision_limit_mm: FiniteFloat | None = Field(default=None, gt=0.)
    slope_pa_m: FiniteFloat
    length_mm: FiniteFloat = Field(gt=0.)
    relaxation: FiniteFloat = Field(gt=0., le=1.)
    max_iterations: int = Field(strict=True, ge=2, le=50)


def interface(view, *, include_wall=False):
    data = view["preview"]["data"]
    setup = Setup.model_validate(data["setup"])
    cfg = setup.flight
    if not cfg or setup.free_flight or len(cfg.markers) != 1:
        raise ValueError("Select one retained wall on a physically restrained assembly.")
    packet = next(packets(view["root"], cfg))
    pin = digest(packet)
    if data["audit"]["sources"]["whisper"][0]["packet_sha256"] != pin:
        raise ValueError("The reviewed wall packet changed.")
    x, t = view["x"], view["cells"]
    if len(packet["triangles"])*(3 if t.shape[1] == 4 else 7) > 150000:
        raise ValueError("Use a smaller feedback study with at most 150,000 wall integration sites.")
    chunks = []

    def collect(points, directions, pressure, area, faces, weights, offset, delta, slots):
        H = sparse.csr_matrix((weights.ravel(), faces.ravel(), np.arange(0, weights.size+1, weights.shape[1])),
                              shape=(len(faces), len(x)))
        if delta is not None:
            rows = np.flatnonzero(offset)
            lift = sparse.csr_matrix((np.ones(len(rows)), (rows, np.arange(len(rows)))),
                                     shape=(len(faces), len(rows)))
            H += lift@delta
        chunks.append((H, points, directions, pressure, area, slots))

    loads, audit = transfer(packet, x, t, data["bodies"], targets=cfg.targets, gap=cfg.max_gap_mm*.001,
                            cosine=cfg.minimum_cosine, origin=setup.origin_m, collect=collect)
    H = sparse.vstack([v[0] for v in chunks], format="csr")
    points, normals, pressure, area = [np.concatenate([v[j] for v in chunks]) for j in range(1, 5)]
    reference = -(pressure*area)[:, None]*normals
    if (not np.allclose(H@x, points, rtol=0., atol=1.e-9) or
            not np.allclose(H@np.ones(len(x)), 1., atol=1.e-10, rtol=0.) or
            not np.allclose(H.T@reference, loads, atol=1.e-11, rtol=1.e-9)):
        raise ValueError("Forward and return wall maps disagree.")
    wall = dict(H=H, points=points, normals=normals, pressure=pressure, area=area, loads=loads,
                packet_sha256=pin, audit=audit, origin=setup.origin_m, reference_pa=cfg.reference_pa)
    if include_wall:
        from .solids import TRI_Q
        rule = np.asarray([p for p, w in TRI_Q]) if t.shape[1] == 10 else np.eye(3)/2+1/6
        face, row = np.divmod(np.concatenate([chunk[5] for chunk in chunks]), len(rule))
        vertices = np.asarray(packet["triangles"])[face]
        P = sparse.csr_matrix((rule[row].ravel(), vertices.ravel(), np.arange(0, vertices.size+1, 3)),
                              shape=(len(face), len(packet["points_m"])))
        gauge = np.asarray(packet["absolute_pressure_pa"])-cfg.reference_pa
        if (not np.allclose(P@packet["points_m"], points, rtol=0., atol=1.e-10)
                or not np.allclose(P@gauge, pressure, rtol=1.e-10, atol=1.e-9)):
            raise ValueError("Wall quadrature point identity changed.")
        wall.update(P=P, packet=packet)
    return wall


def window(view, settings, length_m, evaluate, restore, *, checkpoint=lambda: None, progress=print):
    """Evaluate receives reference XYZ m, normal, motion m, original gauge Pa and trial ID.
    The caller restores its fluid checkpoint before each trial and on exit.
    """
    return _window(view, interface(view), settings, length_m, evaluate, restore, checkpoint, progress)


def _window(view, wall, settings, length_m, evaluate, restore, checkpoint, progress):
    cfg = GeneralFSISettings.model_validate(settings)
    H = wall["H"]
    if cfg.region != wall["audit"]["marker"]:
        raise ValueError("The participant region differs from the retained wall.")
    x, xyz, normal = view["x"], wall["points"], wall["normals"]
    mechanical = view["applied"]-wall["loads"]
    K, free = system(view)
    solve = factor(K[free][:, free])
    history, detail = [], {}
    original = H@view["u"]
    origin = wall["origin"]

    def fluid(u, i):
        progress(f"Pressure feedback trial {i}")
        field = np.asarray(evaluate(xyz.copy(), normal.copy(), u, wall["pressure"].copy(), i), float)
        if (field.shape != wall["pressure"].shape or not np.isfinite(field).all() or
                np.any(field+wall["reference_pa"] < 0.)):
            raise ValueError("A pressure participant must return finite gauge Pa with nonnegative absolute pressure.")
        if i == 1 and not np.allclose(field, wall["pressure"], rtol=1.e-9, atol=1.e-7):
            raise ValueError("First participant load differs from the retained pressure field.")
        return -(field*wall["area"])[:, None]*normal

    def solid(forces, i):
        loads = H.T@forces
        rhs = np.pad((loads+mechanical).ravel(), (0, len(free)-x.size))
        z = expand(solve(rhs[free]), free)
        error = check_residual(K@z, rhs, free)
        u = z[:x.size].reshape(x.shape)
        motion = H@u
        source = wrench(xyz, forces, origin)
        mapped = wrench(x, loads, origin)
        for key in ("force_n", "moment_nm"):
            if not np.allclose(source[key], mapped[key], atol=1.e-9, rtol=1.e-8):
                raise ValueError("Feedback force or moment imbalance.")
        work = float(np.sum(motion*forces))
        if not np.isclose(work, np.sum(u*loads), atol=1.e-12, rtol=1.e-8):
            raise ValueError("Feedback wall work imbalance.")
        if i == 1 and not np.allclose(motion, original, atol=1.e-10, rtol=1.e-5):
            raise ValueError("The first structural trial did not reproduce the reference.")
        detail.update(wall_load=source, wall_work_j=work, free_residual=error,
                      max_member_mm={b["name"]: float(np.linalg.norm(u[b["start"]:b["end"]], axis=1).max()*1000)
                                     for b in view["preview"]["data"]["bodies"]})
        return motion

    def record(row):
        history.append(dict(iteration=row["iteration"], checks=row["checks"], **detail))

    try:
        final = iterate(cfg, initial=np.zeros_like(xyz), length_m=length_m, fluid=fluid, solid=solid,
                        restore=restore, record=record, checkpoint=checkpoint)
    finally:
        restore()
    displacement = np.asarray(final["displacement_out_m"])
    return dict(packet_sha256=wall["packet_sha256"], history=history, origin_m=list(origin),
                motion_mm=history[-1]["max_member_mm"], sites=len(xyz),
                one_way_peak_mm=float(np.linalg.norm(original, axis=1).max()*1000),
                returned_peak_mm=float(np.linalg.norm(displacement, axis=1).max()*1000),
                max_change_mm=float(np.linalg.norm(displacement-original, axis=1).max()*1000))


def run(view, settings, progress):
    cfg = Trial.model_validate(settings)
    flight = view["preview"]["data"]["setup"].get("flight")
    if not flight:
        raise ValueError("A pressure-loaded solution is required.")
    control = GeneralFSISettings(region=flight["markers"][0], relaxation=cfg.relaxation,
                                 max_iterations=cfg.max_iterations, displacement_absolute_m=1.e-12,
                                 force_absolute_n=1.e-10)

    def linear(x, n, u, reference, i):
        return reference+cfg.slope_pa_m*np.sum(n*u, axis=1)

    result = window(view, control, cfg.length_mm*.001, linear, lambda: None, progress=progress)
    if cfg.decision_limit_mm is not None:
        a = result["one_way_peak_mm"] > cfg.decision_limit_mm
        b = result["returned_peak_mm"] > cfg.decision_limit_mm
        result.update(decision_limit_mm=cfg.decision_limit_mm, one_way_exceeds=a, returned_exceeds=b,
                      decision_changed=a != b, peak_difference_mm=result["returned_peak_mm"]-result["one_way_peak_mm"])
    return dict(result, fluid_model="assumed pressure slope", live_cfd=False)
