"""Two bounded, local h-refinements anchored to a reviewed member peak."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
from pydantic import Field, FiniteFloat

from .beam_archives import _bytes
from .models import Record


class Focus(Record):
    part: str = Field(min_length=1, max_length=128)
    centre_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    radius_mm: FiniteFloat = Field(gt=0., le=200.)
    target_mm: FiniteFloat = Field(ge=.2, le=100.)


def add_focus(fields, focus, parts, size):
    if not focus:
        return
    if not any(p["name"] == focus.part and p["role"] not in {"pin", "spar"} for p in parts):
        raise ValueError("Choose a fitted member other than cylindrical stock for local refinement.")
    if not focus.target_mm < size or not 1 <= focus.radius_mm/focus.target_mm <= 18:
        raise ValueError("Use a local target below global size and a radius of 1 to 18 target lengths.")
    zones = fields.setdefault(focus.part, [])
    if len(zones) >= 2048:
        raise ValueError("Too many refinement fields on this member.")
    zones.append((focus.centre_mm, focus.radius_mm, focus.target_mm, "peak"))


def sample(view, focus):
    """Use one stationary physical window, never the new maximum as the second centre."""
    from .fitted_verification import mean_ratio
    from .solids import EDGES
    body = next(b for b in view["preview"]["data"]["bodies"] if b["name"] == focus.part)
    section = slice(body["first"], body["stop"])
    cells = view["cells"][section]
    corners = view["x"][cells[:, :4]]
    point = np.asarray(focus.centre_mm)*.001
    inside = np.linalg.norm(corners.mean(axis=1)-point, axis=1) <= focus.radius_mm*.001
    if not inside.any():
        raise ValueError("No cell centres in the fixed review region. Increase the radius.")
    xyz = corners[inside]
    edges = xyz[:, 1:]-xyz[:, :1]
    volume = np.linalg.det(edges)/6
    stresses = view["stress"][section][inside]
    # Locate the same physical point in the straight parent, including on a shared face.
    ix = np.flatnonzero(((corners.min(axis=1) <= point+1.e-12) &
                         (corners.max(axis=1) >= point-1.e-12)).all(axis=1))
    if not len(ix):
        raise ValueError("The original peak point left the refined member.")
    candidates = corners[ix]
    inv = np.linalg.inv(candidates[:, 1:]-candidates[:, :1])
    tail = np.einsum("bi,bij->bj", point-candidates[:, 0], inv)
    bary = np.column_stack((1-tail.sum(axis=1), tail))
    choice = int(bary.min(axis=1).argmax())
    w = bary[choice]
    if w.min() < -1.e-7:
        raise ValueError("The fixed point is outside this mesh. Review surface discretization.")
    if cells.shape[1] == 10:
        w = np.r_[w*(2*w-1), 4*np.prod(w[np.asarray(EDGES)], axis=1)]
    displacement = w@view["u"][cells[ix[choice]]]
    lengths = np.linalg.norm(xyz[:, np.asarray(EDGES)[:, 0]]-xyz[:, np.asarray(EDGES)[:, 1]], axis=2)
    peak = np.flatnonzero(inside)[stresses.argmax()]
    order = np.argsort(stresses)
    if np.any(volume <= 0) or not np.isfinite(stresses).all():
        raise ValueError("Invalid local volumes or stresses.")
    # Weight by physical volume so a dense ring of small cells cannot dominate the percentile.
    weights = np.cumsum(volume[order])
    p95 = stresses[order[np.searchsorted(weights, .95*weights[-1])]]
    extra = dict(peak_centre_mm=(1000*corners[peak].mean(axis=0)).tolist(),
                 p95_pa=float(p95),
                 hotspot_volume_fraction=float(volume[stresses >= .9*stresses.max()].sum()/weights[-1]))
    if "operators" in view:
        from .fitted_footprint import peak_loads
        extra["peak_loads"] = peak_loads(view, focus.part, cells[peak])
    return dict(**extra, region_cells=len(xyz), volume_m3=float(volume.sum()),
                median_edge_mm=float(np.median(lengths)*1000),
                min_mean_ratio=float(mean_ratio(xyz).min()), point_displacement_m=displacement.tolist(),
                rms_pa=float(np.sqrt(np.average(stresses**2, weights=volume))),
                peak_pa=float(stresses.max()))


def diagnose(rows, tolerance, *, displacement_floor_m=1.e-12, stress_floor_pa=1.e-6):
    if not all(np.isfinite(v) and v >= 0 for v in (displacement_floor_m, stress_floor_pa)):
        raise ValueError("Use nonnegative absolute resolution thresholds.")
    if len(rows) != 3 or not 0 < tolerance <= 1.:
        raise ValueError("Use three meshes and a positive relative change limit.")
    warnings, changes = [], []
    for a, b in zip(rows, rows[1:]):
        delta = {}
        if b["region_cells"] <= a["region_cells"] or b["median_edge_mm"] >= a["median_edge_mm"]:
            warnings.append("Local resolution did not increase. Check sizing fields and surface curvature.")
        for key in ("rms_pa", "peak_pa", "volume_m3", "point_displacement_m"):
            left, right = np.asarray(a[key]), np.asarray(b[key])
            denom = np.linalg.norm(right)
            value = float(np.linalg.norm(left-right)/denom) if denom else None
            floor = displacement_floor_m if key == "point_displacement_m" else stress_floor_pa
            if key != "volume_m3" and max(np.linalg.norm(left), denom) <= floor:
                value = 0.
            delta[key] = value
            if value is None or value > tolerance:
                warnings.append("Review "+dict(rms_pa="regional RMS stress", peak_pa="regional peak stress",
                    volume_m3="the sampled volume", point_displacement_m="fixed-point displacement")[key]+".")
        changes.append(delta)
    rising = all(b["peak_pa"] > a["peak_pa"] for a, b in zip(rows, rows[1:]))
    last = changes[-1]
    suspect = bool(rising and (last["peak_pa"] or 0.) > tolerance and
                   last["rms_pa"] is not None and last["rms_pa"] <= tolerance)
    if suspect:
        warnings.append("Possible stress singularity. Check sharp edges, restraints and joint footprints.")
    if min(row["min_mean_ratio"] for row in rows) < .1:
        warnings.append("Inspect poorly shaped cells using Mesh mean ratio.")
    # Never allow a smooth statistic to hide a moving or unresolved point peak.
    status = "incomplete"
    if all("p95_pa" in row for row in rows):
        for a, b, change in zip(rows, rows[1:], changes):
            change["peak_shift_mm"] = float(np.linalg.norm(np.subtract(
                a["peak_centre_mm"], b["peak_centre_mm"])))
            change["p95_pa"] = abs(a["p95_pa"]/b["p95_pa"]-1.) if b["p95_pa"] > 0 else None
            if max(abs(a["p95_pa"]), abs(b["p95_pa"])) <= stress_floor_pa:
                change["p95_pa"] = 0.
            if change["p95_pa"] is None or change["p95_pa"] > tolerance:
                warnings.append("Review volume-weighted 95th percentile stress.")
            if change["peak_shift_mm"] > a["median_edge_mm"]:
                warnings.append("Peak moved by more than one previous median edge. Inspect competing sites.")
        if min(row["region_cells"] for row in rows) < 20:
            warnings.append("Fewer than 20 cells in a review region. Refine before comparing tails.")
        status = "review" if warnings else "stable"
    return dict(changes=changes, possible_singularity=suspect, warnings=list(dict.fromkeys(warnings)),
                local_status=status)


def run(request, progress):
    from .fitted_case import Setup, digest
    from .fitted_study import prepare, study
    from .fitted_strength import compact
    from .fitted_verification import inspect
    root = Path(request["directory"]).absolute()
    output = Path(request["output"]).absolute()
    if output.resolve().is_relative_to(root.resolve()):
        raise ValueError("Save the refinement series outside the retained study.")
    report = root/"solution"/"report.json"

    def check_original():
        if (digest(json.loads(_bytes(report, 32*1024**2))) != request["report"]
                or digest(json.loads(_bytes(root/"preview.json", 32*1024**2))["data"]) != request["pin"]):
            raise ValueError("Original solution changed. Reopen the study.")

    tolerance = float(request["tolerance_percent"])
    if not 0 < tolerance <= 100.:
        raise ValueError("Select a change limit within (0, 100] percent.")
    check_original()
    baseline = study(root, progress=progress, include_operators=True)
    if baseline["preview"]["sha256"] != request["pin"] or "report" not in baseline:
        raise ValueError("Select a verified, solved baseline.")
    case = Setup.model_validate(baseline["preview"]["data"]["setup"])
    active = case.focus
    if active and (request["part"] != active.part or request["radius_mm"] != active.radius_mm
                   or not request["first_mm"] < active.target_mm):
        raise ValueError("Continue with the captured member, radius and smaller sizes.")
    levels = [inspect(baseline)]
    name = request["part"]
    if name not in levels[0]["members"]:
        raise ValueError("Unknown member for local refinement.")
    part = levels[0]["members"][name]
    if not part["peak_von_mises_pa"] > 0:
        raise ValueError("Select a member with nonzero stress.")
    peak = list(active.centre_mm) if active else (1000*np.asarray(part["peak_centre_m"])).tolist()
    fields = [Focus(part=name, centre_mm=peak, radius_mm=request["radius_mm"], target_mm=request[key])
              for key in ("first_mm", "second_mm")]
    if fields[1].target_mm >= fields[0].target_mm:
        raise ValueError("Choose decreasing local target sizes.")
    for focus in fields:
        add_focus({}, focus, baseline["preview"]["data"]["bodies"], case.size_mm)
    snapshots = [sample(baseline, fields[0])]
    del baseline
    output.mkdir(exist_ok=True, parents=True)
    target = output/("refinement-"+uuid4().hex[:16])
    with TemporaryDirectory(dir=output) as temporary:
        stage = Path(temporary)/"series"
        for focus in fields:
            check_original()
            case.focus = focus
            path, pin = prepare(root/"kit", case, stage, pressure_source=root/"pressure" if case.flight else None,
                                progress=progress)
            view = study(path, solve_pin=pin, progress=progress, include_operators=True)
            levels.append(inspect(view))
            snapshots.append(sample(view, focus))
            del view
        check_original()
        meshes = compact(levels)
        local = dict(part=name, centre_mm=peak, radius_mm=fields[0].radius_mm, samples=snapshots,
                     tolerance_percent=tolerance)
        local.update(diagnose(snapshots, local["tolerance_percent"]/100.))
        result = dict(format="anvil-local-refinement-v1", baseline_pin=request["pin"],
                      baseline_report=request["report"], member_trends=meshes,
                      local=local, fine_folder=path.name, pin=pin,
                      report=digest(json.loads(_bytes(path/"solution"/"report.json", 32*1024**2))))
        with (stage/"comparison.json").open("x", encoding="utf-8") as stream:
            json.dump(result, stream, allow_nan=False, indent=2)
        stage.rename(target)
    return dict(result, directory=str(target/path.name))


def describe(local):
    xyz = ", ".join(f"{v:.5g}" for v in local["centre_mm"])
    lines = [f'Local refinement of {local["part"]}    limit {local["tolerance_percent"]:g}%',
             f'Fixed centre ({xyz}) mm    radius {local["radius_mm"]:g} mm',
             "Level | cells | median edge [mm] | min mean ratio | displacement [mm] | RMS / peak [MPa]"]
    for i, s in enumerate(local["samples"]):
        lines.append(f'{i}    {s["region_cells"]:,}    {s["median_edge_mm"]:.4g}    '
                     f'{s["min_mean_ratio"]:.4g}    {1000*np.linalg.norm(s["point_displacement_m"]):.5g}    '
                     f'{s["rms_pa"]*1.e-6:.5g} / {s["peak_pa"]*1.e-6:.5g}')
    lines.append("Changes against finer mesh    displacement | RMS | peak | sampled volume")
    for i, changes in enumerate(local["changes"]):
        values = [changes[key] for key in ("point_displacement_m", "rms_pa", "peak_pa", "volume_m3")]
        lines.append(f"{i} to {i+1}    "+"    ".join(f"{v:.2%}" if v is not None else "zero reference"
                                                   for v in values))
    for i, row in enumerate(local["samples"]):
        if "peak_loads" not in row:
            continue
        loads = row["peak_loads"]
        centre = ", ".join(f"{v:.5g}" for v in row["peak_centre_mm"])
        lines.append(f'Level {i} peak cell ({centre}) mm    applied nodal norm {loads["applied_norm_n"]:.4g} N')
        for item in loads["connections"]:
            lines.append(f'   {item["kind"]}    {item["joint"]}    nodal norm {item["norm_n"]:.4g} N')
    if local.get("local_status", "incomplete") != "incomplete":
        lines.append("Two successive local checks    "+local["local_status"].upper())
        for i, row in enumerate(local["samples"]):
            lines.append(f'Level {i}    volume P95 {row["p95_pa"]*1.e-6:.5g} MPa    '
                         f'volume at or above 90% of peak {row["hotspot_volume_fraction"]:.2%}')
        for i, change in enumerate(local["changes"]):
            lines.append(f'{i} to {i+1}    peak travel {change["peak_shift_mm"]:.5g} mm')
    lines.extend(local["warnings"] or ["Within the selected local checks. Review other members separately."])
    return "\n".join(lines)
