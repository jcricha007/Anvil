"""Paired physical probes and controlled connection trials on the wing reference."""
import argparse
import json
from pathlib import Path

import numpy as np

from . import fitted_adaptive, fitted_crosscheck, fitted_skin, wing_fixture
from .fitted_case import SkinProbe
from .fitted_case import digest
from .wing_reference import reference, solve, receipt


def observe(view):
    record = receipt(view)
    data = view["preview"]["data"]
    sites = {}
    for key, (part, xyz) in wing_fixture.SITES.items():
        focus = fitted_adaptive.Focus(part=part, centre_mm=xyz, radius_mm=1.7, target_mm=1.)
        body = next(b for b in data["bodies"] if b["name"] == part)
        cells = view["cells"][body["first"]:body["stop"]]
        delta = np.array([0., 0., 2.]) if part == "Skin" else np.array([2., 0., 0.])
        probe = SkinProbe(part=part, start_mm=xyz-delta, end_mm=xyz+delta, intervals=3)
        wall = fitted_skin.trace(view["x"]*1000, cells, probe)
        sites[key] = dict(**fitted_adaptive.sample(view, focus), wall=wall,
                          wall_resolved=bool(fitted_skin.sufficient(wall)))
    physical = {k: v for k, v in data["setup"].items() if k != "size_mm"}
    record.update(sites=sites, physical_sha256=digest(physical), elements=len(view["cells"]), nodes=len(view["x"]),
                  global_peak_member=max(record["members"], key=lambda k: record["members"][k]["peak_von_mises_pa"]),
                  root_loads={r["label"]: r["force_on_a_n"] for r in record["connections"] if r["b"] == "Root"},
                  root_springs={r["label"]: r["stiffness_n_m"] for r in data["audit"]["connectors"]
                                if r["b"] == "Root"})
    return record


def classify(rows):
    if len(rows) != 3 or len({r["mesh_sha256"] for r in rows}) != 3:
        raise ValueError("Use three distinct meshes.")
    for r in rows[1:]:
        if any(r[k] != rows[0][k] for k in ("physical_sha256", "case", "order", "materials", "probes_mm", "root_springs")):
            raise ValueError("Hold the physical reference fixed across all levels.")
    result = {}
    for site in wing_fixture.SITES:
        samples = [r["sites"][site] for r in rows]
        status = fitted_adaptive.diagnose(samples, .05)
        if not samples[-1]["wall_resolved"]:
            status["warnings"].append("Fine mesh lacks three resolved wall intervals.")
        if status["warnings"]:
            status["local_status"] = "review"
        result[site] = status
    return result


def series(root, case="shear", *, ccx=None):
    root = Path(root)
    root.mkdir(parents=True)
    pin = wing_fixture.kit(root/"kit")
    result = dict(format="anvil-wing-series-v1", case=case, frame="installed XYZ", orders={},
                  strength="unqualified", stress_tolerance=.05)
    for order in ("C3D4", "C3D10"):
        rows = []
        for level in (1, 2, 3):
            view = solve(root/"kit", root/order/str(level), reference(pin, case, order, level))
            row = observe(view)
            if ccx and level == 1:
                comparison = fitted_crosscheck.run(view, executable=ccx)
                comparison["within_tolerance"] = all(comparison[k]["relative_l2"] <= 1.e-5
                                                      for k in ("displacement_m", "von_mises_pa"))
                row["crosscheck"] = comparison
            rows.append(row)
        result["orders"][order] = dict(levels=rows, diagnostics=classify(rows))
    result["connections"] = sensitivities(root, case, result["orders"]["C3D4"]["levels"][1])
    wall = observe(solve(root/"kit", root/"wall", reference(pin, case, "C3D4", 2), wall_level=4))
    result["wall_only"] = wall
    (root/"series.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf8")
    return result


def sensitivities(root, case, baseline):
    """One input at a time on the middle linear mesh, with a fixed external wrench."""
    trials = {}
    for name, options in (("sampling", dict(sampling=8)), ("footprint", dict(width=6.)),
                          ("seat", dict(seat_mm=.4)), ("support", {})):
        path = root/name
        path.mkdir()
        pin = wing_fixture.kit(path/"kit", **options)
        settings = reference(pin, case, "C3D4", 2, compliant=name == "support")
        trial = observe(solve(path/"kit", path, settings))
        if trial["mesh_sha256"] != baseline["mesh_sha256"]:
            raise ValueError("A connection trial changed the mesh.")
        if name == "sampling" and not np.isclose(trial["root_springs"]["Skin|Root"],
                                                baseline["root_springs"]["Skin|Root"], rtol=1.e-12):
            raise ValueError("Sampling trial changed total stiffness.")
        for site, row in trial["sites"].items():
            before = baseline["sites"][site]
            row["peak_change_pa"] = row["peak_pa"]-before["peak_pa"]
            row["peak_travel_mm"] = float(np.linalg.norm(np.subtract(row["peak_centre_mm"],
                                                                    before["peak_centre_mm"])))
            row["motion_change_m"] = np.subtract(row["point_displacement_m"], before["point_displacement_m"]).tolist()
        trials[name] = trial
    largest = {s: max(trials, key=lambda k: abs(trials[k]["sites"][s]["peak_change_pa"]))
               for s in wing_fixture.SITES}
    return dict(trials=trials, largest_absolute_peak_effect=largest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--case", choices=["shear", "couple"], default="shear")
    parser.add_argument("--ccx", type=Path)
    args = parser.parse_args()
    record = series(args.directory, args.case, ccx=args.ccx)
    for order, row in record["orders"].items():
        print(order, {s: d["local_status"] for s, d in row["diagnostics"].items()})
        if args.ccx and not row["levels"][0]["crosscheck"]["within_tolerance"]:
            raise SystemExit("Review the independent comparison in series.json.")


if __name__ == "__main__":
    main()
