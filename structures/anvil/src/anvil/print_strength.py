"""Directional, linear-static screening of one verified HELIX printed solid."""
from math import cos, radians, sin
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, model_serializer, model_validator

from .io import case_digest
from .models import Record
from .printed_cad import verify_mesh
from .solids import GAUSS, SolidCase, applied_forces, shape

Positive = Annotated[float, Field(strict=True, gt=0, le=1e9)]
Number = Annotated[float, Field(strict=True)]
Triple = tuple[Positive, Positive, Positive]
MODES = ("1 tension", "2 tension", "3 opening", "1 compression", "2 compression",
         "3 compression", "12 shear", "13 sliding", "23 sliding")


class PrintCard(Record):
    """Directional deposited material. Pair order everywhere is 12, 13, 23."""
    format: Literal["anvil-print-card-1"]
    step_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence: str = Field(min_length=1, max_length=1024)
    conditions: str = Field(min_length=1, max_length=1024)
    axis1_deg: Number = Field(ge=-360, le=360)
    young_mpa: Triple
    poisson: tuple[Number, Number, Number]
    shear_modulus_mpa: Triple
    tension_mpa: Triple
    compression_mpa: Triple
    shear_limit_mpa: Triple
    direction_mode: Literal["uniform", "roads"] = "uniform"

    @model_serializer(mode="wrap")
    def preserve_original_cards(self, handler):
        data = handler(self)
        if self.direction_mode == "uniform":
            data.pop("direction_mode", None)
        return data

    def compliance(self):
        e1, e2, e3 = self.young_mpa
        p12, p13, p23 = self.poisson
        g12, g13, g23 = self.shear_modulus_mpa
        s = np.diag([1/e1, 1/e2, 1/e3, 1/g12, 1/g23, 1/g13])
        s[1, 0] = s[0, 1] = -p12/e1
        s[2, 0] = s[0, 2] = -p13/e1
        s[2, 1] = s[1, 2] = -p23/e2
        return s * 1e-6

    @model_validator(mode="after")
    def reviewed(self):
        if not self.evidence.strip() or not self.conditions.strip():
            raise ValueError("Identify the property source and applicable print/test conditions.")
        s = self.compliance()
        if not np.isfinite(s).all() or np.linalg.eigvalsh(s).min() <= 0 or np.linalg.cond(s) > 1e10:
            raise ValueError("Print compliance must be positive definite and well conditioned.")
        return self


def card_template(row):
    return dict(format="anvil-print-card-1", step_sha256=row["sha256"], evidence="",
                conditions="", direction_mode="uniform", axis1_deg=None, **{key: [None]*3 for key in (
                    "young_mpa", "poisson", "shear_modulus_mpa", "tension_mpa",
                    "compression_mpa", "shear_limit_mpa")})


def read_card(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Select one print card up to 64 KiB.")
    return PrintCard.model_validate_json(path.read_text(encoding="utf-8-sig"))


def axes(profile, angle):
    """Rows are material axes in aircraft XYZ. Match HELIX's X then Y then Z."""
    xyz = [profile[key] for key in ("roll", "pitch", "yaw")]
    if not all(type(v) in (float, int) and -360 <= v <= 360 for v in xyz):
        raise ValueError("Invalid HELIX build orientation.")
    x, y, z = map(radians, (xyz[0], xyz[1], xyz[2]-angle))
    rx = np.array([[1, 0, 0], [0, cos(x), -sin(x)], [0, sin(x), cos(x)]])
    ry = np.array([[cos(y), 0, sin(y)], [0, 1, 0], [-sin(y), 0, cos(y)]])
    rz = np.array([[cos(z), -sin(z), 0], [sin(z), cos(z), 0], [0, 0, 1]])
    return rz @ ry @ rx


def stress_map(frame):
    # Rotate each unit symmetric stress tensor. The work-conjugate map
    # for engineering strain is the inverse transpose of this matrix.
    unit = np.eye(6)[:, [[0, 3, 5], [3, 1, 4], [5, 4, 2]]]
    local = frame @ unit @ frame.T
    return local[:, [0, 1, 2, 0, 1, 2], [0, 1, 2, 1, 2, 0]].T


class PrintRequest(Record):
    kind: Literal["printed_static"] = "printed_static"
    base: SolidCase  # supplies mesh and boundary conditions only
    part: dict
    card: PrintCard

    @property
    def mesh(self):
        return self.base.mesh

    @property
    def frame(self):
        return axes(self.part["profile"], self.card.axis1_deg)

    def material_field(self):
        if self.card.direction_mode == "uniform":
            return self.frame, None
        from .print_roads import road_angles
        angles, info = road_angles(self)
        bins, assignment = np.unique(angles, return_inverse=True)
        frames = np.asarray([axes(self.part["profile"], deg+self.card.axis1_deg) for deg in bins])
        info["bed_angles_deg"] = bins.tolist()
        info["axis1_offset_deg"] = self.card.axis1_deg
        return frames[assignment], (angles, info)

    def stiffness(self, frame=None):
        if frame is None:
            frame, _ = self.material_field()
        if frame.ndim == 3:
            unique, ids = np.unique(frame, axis=0, return_inverse=True)
            return np.asarray([self.stiffness(f) for f in unique])[ids]
        a = stress_map(frame)
        c = np.linalg.inv(a.T @ self.card.compliance() @ a)
        # Suppress machine noise in nominally zero terms for deck replay.
        c[np.abs(c) < np.max(np.abs(c))*1e-14] = 0
        return (c+c.T)/2

    @model_validator(mode="after")
    def bound(self):
        if self.card.step_sha256 != self.part["sha256"]:
            raise ValueError("Card must reference this HELIX STEP and print assignment.")
        verify_mesh(self.mesh, self.part)
        if not np.any(applied_forces(self.base)):
            raise ValueError("Apply a nonzero load before checking printed strength.")
        self.stiffness(self.frame)
        return self


def evaluate(request, stress_pa, *, field=None):
    """Signed, independent maximum-stress limits. Never average across layers."""
    frame, roads = request.material_field() if field is None else field
    stress = np.asarray(stress_pa, float)
    if stress.shape != (len(request.mesh.tetrahedra), 4, 6) or not np.isfinite(stress).all():
        raise ValueError("Expected four finite Gauss stresses per quadratic tetrahedron.")
    if roads is None:
        local = stress @ stress_map(frame).T * 1e-6
    else:
        unique, ids = np.unique(frame, axis=0, return_inverse=True)
        maps = np.asarray([stress_map(f) for f in unique])
        local = stress @ maps[ids].transpose(0, 2, 1) * 1e-6
    card = request.card
    limits = card.tension_mpa + card.compression_mpa + card.shear_limit_mpa
    demand = np.concatenate((local[..., :3], -local[..., :3], abs(local[..., [3, 5, 4]])), axis=-1)
    utilization = np.maximum(demand, 0.) / np.asarray(limits)
    peaks = {}
    for i, mode in enumerate(MODES):
        field = demand[..., i]
        e, q = np.unravel_index(field.argmax(), field.shape)
        peak = max(0., float(field[e, q]))
        ratio = peak/limits[i]
        ids = request.mesh.tetrahedra[e]
        xyz = shape(GAUSS[q])[0] @ np.asarray([request.mesh.nodes[j] for j in ids])
        peaks[mode] = dict(demand_mpa=peak, limit_mpa=limits[i], utilization=ratio,
                           reserve_factor=1/ratio if ratio else None,
                           element=int(e)+1 if peak else None, point=int(q)+1 if peak else None,
                           aircraft_mm=(xyz*1e3).tolist() if peak else None)
    def controlling(indices):
        mode = max((MODES[i] for i in indices), key=lambda m: peaks[m]["utilization"])
        return dict(mode=mode if peaks[mode]["utilization"] else None, **peaks[mode])
    governing = controlling(range(9))
    report = dict(criterion="independent maximum stress", material_axes_xyz=request.frame.tolist(),
                governing=governing, interlayer=controlling((2, 5, 7, 8)), modes=peaks,
                limit_exceeded=governing["utilization"] > 1,
                element_peaks=dict(print_utilization=utilization.max(axis=(1, 2)).tolist(),
                    interlayer_utilization=utilization[..., [2, 5, 7, 8]].max(axis=(1, 2)).tolist()),
                scope="Screening only. One orthotropic material frame, perfect bonds, no mixed-mode damage, delamination growth or per-road rotation.")


    if roads is not None:
        angles, info = roads
        report.pop("material_axes_xyz")
        report["road_assignment"] = info
        report["element_peaks"]["road_angle_deg"] = angles.tolist()
        report["scope"] = ("One road direction per element centre, nearest centreline at overlaps. "
                           "Perfect bonds, independent limits, no crack growth.")
    return report


def deck(request):
    from .calculix import render_solid_deck
    return render_solid_deck(request.base, stiffness_pa=request.stiffness())


def result(request, raw):
    from .solid_results import solid_result
    field = request.material_field()
    data = solid_result(request.base, raw, stiffness_pa=request.stiffness(field[0]))
    data.update(kind="printed_static_result", request_sha256=case_digest(request),
                print_strength=evaluate(request, raw["ip_stress_pa"], field=field))
    return data


def solve(request, root, **options):
    from .calculix import _solve_static
    request = PrintRequest.model_validate(request.model_dump())
    return _solve_static(request, root, deck=deck(request), check_result=result,
                         kind="printed_static_run", prefix="printed", **options)


def reopen(directory):
    from .solid_archives import _read_static_run
    return _read_static_run(directory, case_type=PrintRequest, render_deck=deck,
                            check_result=result, kind="printed_static_run")


def summary(folder):
    loaded = reopen(folder)
    strength = loaded["result"]["print_strength"]
    return dict(solve=str(folder), physical_checks_passed=loaded["result"]["passed"],
                print_strength={k: v for k, v in strength.items() if k != "element_peaks"})
