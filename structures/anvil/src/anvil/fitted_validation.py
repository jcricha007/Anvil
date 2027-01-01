"""Independent axial benchmark and signed fixed-location hardware comparisons."""
from itertools import permutations
import csv
import io

import numpy as np
from scipy import sparse
from pydantic import Field, FiniteFloat
from typing import Literal

from .models import Record
from .fitted_elasticity import tangent
from .fitted_quadratic import upgrade
from .fitted_mechanics import factor, expand
from .helix_connections import Card
from .solids import shape

HEADER = ("specimen", "sensor", "member", "x_mm", "y_mm", "z_mm", "axis", "measured_mm", "tolerance_mm")


def axial(quadratic):
    """Prismatic cube, zero Poisson contraction, exactly integrated end traction."""
    length, E, load = .01, 2.e9, 400.
    x = length*np.array([[int(c) for c in f"{i:03b}"] for i in range(8)], dtype=float)
    t = []
    for i, j, k in permutations([1, 2, 4]):
        ids = [0, i, i+j, 7]
        if np.linalg.det(x[ids[1:]]) < 0:
            ids[1], ids[2] = ids[2], ids[1]
        t.append(ids)
    t = np.asarray(t, dtype=np.int32)
    bodies = [dict(name="bar", start=0, end=8, first=0, stop=6)]
    if quadratic:
        x, t, bodies = upgrade(x, t, bodies)
    right = np.flatnonzero(x[:, 0] == length)
    f = np.zeros_like(x)
    # Two equal area end triangles with the shared diagonal (4,7).
    if quadratic:
        for node in right[right >= 8]:
            f[node, 0] = load*(2 if np.allclose(x[node, 1:], length/2) else 1)/6
    else:
        f[right, 0] = load*np.array([2, 1, 1, 2])/6
    K = tangent(x, t, bodies, {"bar": Card(name="reference", E_GPa=E*1.e-9, nu=0.,
                                         density_kg_m3=1.)}, sparse.csr_matrix((1, len(x))), np.ones(1))
    if quadratic:
        upper = K.upper()
        K = upper+upper.T-sparse.diags(upper.diagonal())
    free = np.repeat(x[:, 0] > 0, 3)
    z = expand(factor(K[free][:, free])(f.ravel()[free]), free)
    extension = load/(E*length)
    exact = np.zeros_like(x)
    exact[:, 0] = x[:, 0]*extension/length
    error = float(np.linalg.norm(z-exact.ravel())/np.linalg.norm(exact))
    reaction = float((K@z).reshape(-1, 3)[x[:, 0] == 0, 0].sum())
    work = float(.5*z@(K@z))
    if (not error < 1.e-8 or abs(reaction+load) > 1.e-6 or
            not np.isclose(work, .5*load*extension, rtol=1.e-8, atol=0)):
        raise ValueError("The independent axial benchmark failed.")
    return dict(extension_mm=float(1000*z.reshape(-1, 3)[right, 0].mean()), exact_mm=1000*extension,
                relative_error=error, reaction_n=reaction, strain_energy_j=work)


class Reading(Record):
    specimen: str = Field(min_length=1, max_length=120)
    sensor: str = Field(min_length=1, max_length=120)
    member: str = Field(min_length=1, max_length=128)
    x_mm: FiniteFloat
    y_mm: FiniteFloat
    z_mm: FiniteFloat
    axis: Literal["X", "Y", "Z"]
    measured_mm: FiniteFloat
    tolerance_mm: FiniteFloat = Field(gt=0.)


def locate_sensor(view, b, r, *, scalar=False):
    """Locate a sensor once for any number of fields on this mesh."""
    ids = view["cells"][b["first"]:b["stop"]]
    target = np.array([r.x_mm, r.y_mm, r.z_mm])*.001
    samples = []
    for i in range(0, len(ids), 16000):
        cells = ids[i:i+16000]
        corners = view["x"][cells[:, :4]]
        hit = ((corners.min(1) <= target+1.e-12) & (corners.max(1) >= target-1.e-12)).all(1)
        for cell, tet in zip(cells[hit], corners[hit]):
            tail = np.linalg.solve((tet[1:]-tet[:1]).T, target-tet[0])
            bary = np.r_[1-tail.sum(), tail]
            if bary.min() >= -1.e-8:
                w = shape(bary)[0] if len(cell) == 10 else bary
                samples.append((cell, w))
    if not samples:
        raise ValueError("Sensor outside its member or ambiguous at an interface / "+r.sensor)
    axis = "XYZ".index(r.axis)

    def evaluate(field):
        values = [float(w@field[cell]) if scalar else float(w@field[cell, axis])*1000 for cell, w in samples]
        if not np.isfinite(values).all() or np.ptp(values) > 1.e-6:
            raise ValueError("Sensor outside its member or ambiguous at an interface / "+r.sensor)
        return float(np.mean(values))
    return evaluate


def sensor(view, b, r):
    return locate_sensor(view, b, r)(view["u"])


def run(view, settings, progress):
    if not settings:
        return dict(C3D4=axial(False), C3D10=axial(True))
    if view["preview"]["data"]["setup"].get("free_flight"):
        raise ValueError("Compare displacement against a physical fixture.")
    if not str(settings.get("source", "")).strip() or not str(settings.get("fixture", "")).strip():
        raise ValueError("Record the test source, fixture and load conditions.")
    raw = settings["readings"]
    if not isinstance(raw, str) or len(raw) > 256*1024:
        raise ValueError("Provide a bounded instrument CSV.")
    table = csv.reader(io.StringIO(raw.lstrip("\ufeff")), strict=True)
    if tuple(next(table, [])) != HEADER:
        raise ValueError("Expected "+",".join(HEADER))
    bodies = {b["name"]: b for b in view["preview"]["data"]["bodies"]}
    seen, rows = set(), []
    for row in table:
        r = Reading.model_validate(dict(zip(HEADER, row, strict=True)))
        key = (r.specimen, r.sensor, r.axis)
        if r.member not in bodies or key in seen or len(rows) >= 256:
            raise ValueError("Check member IDs, unique sensors and the 256-row limit.")
        seen.add(key)
        prediction = sensor(view, bodies[r.member], r)
        error = prediction-r.measured_mm
        rows.append(dict(**r.model_dump(), predicted_mm=prediction, error_mm=error,
                         within_tolerance=abs(error) <= r.tolerance_mm))
    if not rows:
        raise ValueError("Add at least one measurement.")
    return dict(within_tolerance=sum(r["within_tolerance"] for r in rows), count=len(rows),
                rmse_mm=float(np.sqrt(np.mean([r["error_mm"]**2 for r in rows]))), readings=rows)
