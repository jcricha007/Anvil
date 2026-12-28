"""Check a declared scalar joint stiffness against independent, zeroed coupon traces."""
import csv
import hashlib
import io
import math
from pathlib import Path

import numpy as np

from .beam_archives import _bytes

COLUMNS = ["joint", "source", "specimen", "set", "displacement_mm", "force_n"]


def validate(path, connectors, limit_percent):
    """No fitting back into a solved assembly. Demand separate validation specimens."""
    if not 0 < limit_percent < 100:
        raise ValueError("Choose a positive force error limit below 100%.")
    raw = _bytes(Path(path), 2*1024**2)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if reader.fieldnames != COLUMNS:
        raise ValueError("Required CSV header is "+",".join(COLUMNS))
    traces, roles = {}, {}
    target = None
    for i, row in enumerate(reader, 2):
        if i > 20001 or None in row or any(not v or not v.strip() for v in row.values()):
            raise ValueError("Expected at most 20,000 complete coupon observations.")
        label, source, specimen, role, travel, load = (row[k].strip() for k in COLUMNS)
        if target is None:
            target = label
        if label != target or role not in {"fit", "check"}:
            raise ValueError("Use one installed joint with fit and check rows.")
        if any(not v.isprintable() or len(v) > 256 for v in (source, specimen, label)):
            raise ValueError("Use short printable joint, source and specimen identifiers.")
        ident = specimen.casefold()
        if roles.setdefault(ident, (role, source)) != (role, source):
            raise ValueError("Keep each specimen in one set with one source.")
        try:
            d, f = .001*float(travel), float(load)
        except ValueError as exc:
            raise ValueError(f"Invalid displacement or force at row {i}.") from exc
        if not (0 <= d <= 1. and 0 <= f <= 1.e10) or (d == 0.) != (f == 0.):
            raise ValueError("Use finite, positive loading magnitudes with a zeroed origin.")
        if not d:
            continue
        trace = traces.setdefault(ident, [])
        if trace and (d <= trace[-1][0] or f < trace[-1][1]):
            raise ValueError("Provide one monotonic loading segment per specimen.")
        trace.append((d, f))
    if (not traces or any(len(t) < 3 for t in traces.values()) or
            {roles[j][0] for j in traces} != {"fit", "check"}):
        raise ValueError("Use at least three loaded points on a fit specimen and a separate check specimen.")
    matches = [r for r in connectors if r["label"] == target]
    if len(matches) != 1:
        raise ValueError("Use an exact unique connector label from the installed report.")
    specified = float(matches[0]["stiffness_n_m"])
    calibration = np.array([p for j, trace in traces.items() if roles[j][0] == "fit" for p in trace])
    d, f = calibration.T
    if not d@d > 0:
        raise ValueError("Insufficient measurable displacement.")
    fitted = float((d@f)/(d@d))
    if not all(math.isfinite(v) and v > 0 for v in (specified, fitted)):
        raise ValueError("Invalid measured or configured stiffness.")
    errors = []
    for j, rows in traces.items():
        role, source = roles[j]
        if role != "check":
            continue
        travel, force = np.array(rows).T
        if travel.min() < d.min() or travel.max() > d.max():
            raise ValueError("Check displacements must stay inside the measured fitting range.")
        if any(rows == fit for key, fit in traces.items() if roles[key][0] == "fit"):
            raise ValueError("A copied fit trace cannot establish independent agreement.")
        errors.append(dict(specimen=j, source=source, points=len(rows),
            configured_percent=float(np.max(np.abs(specified*travel/force-1))*100),
            fitted_percent=float(np.max(np.abs(fitted*travel/force-1))*100)))
    return dict(joint=target, kind=matches[0]["kind"], data_sha256=hashlib.sha256(raw).hexdigest(),
                configured_n_m=specified, fitted_n_m=fitted, limit_percent=float(limit_percent),
                fit_sources=[dict(specimen=j, source=roles[j][1]) for j in traces if roles[j][0]=="fit"],
                fit_range_mm=[float(d.min()*1000), float(d.max()*1000)], checks=errors,
                within_limit=all(r["configured_percent"] <= limit_percent for r in errors))


def describe(data):
    lines = [f'Coupon check   {data["joint"]}   {data["kind"]}    SHA256 {data["data_sha256"]}',
             f'Configured {data["configured_n_m"]:.6g} N/m   fit {data["fitted_n_m"]:.6g} N/m',
             f'Fit range [mm] {data["fit_range_mm"]}    pointwise force limit {data["limit_percent"]:g}%']
    for r in data["fit_sources"]:
        lines.append(f'Fit    {r["source"]}    {r["specimen"]}')
    for r in data["checks"]:
        lines.append(f'Check    {r["source"]}    {r["specimen"]}    maximum force error    '
                     f'configured {r["configured_percent"]:.3g}%    fit {r["fitted_percent"]:.3g}%')
    lines.append("Configured stiffness within limit." if data["within_limit"] else "Review configured stiffness.")
    lines.append("This comparison leaves the solved assembly unchanged. Check the loading direction and fixture.")
    return "\n".join(lines)
