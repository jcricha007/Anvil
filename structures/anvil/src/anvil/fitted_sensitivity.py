"""One-factor static sensitivity on a replayed mesh with identical applied forces."""
import numpy as np

from .fitted_case import Setup, materials, read_kit
from .fitted_links import joints
from .fitted_elasticity import check, solve, tangent


def _solution(matrix, f, fixed, x, t, bodies, cards):
    if not len(fixed):
        from .fitted_conditions import free_solve
        return free_solve(matrix, f, x, t, bodies, cards)
    return solve(matrix, f, fixed)


def variations(setup, supports=None):
    raw = setup.model_dump(mode="json")
    for key in ("bond_modulus_pa", "fastener_n_m", "seats", "overrides"):
        if not raw[key]:
            continue
        updated = setup.model_dump(mode="json")
        if key == "seats":
            for seat in updated[key]:
                seat["total_n_m"] *= .5
        elif key == "bond_modulus_pa" and setup.interfaces and setup.interfaces.root_bond_pa:
            updated[key] *= .5
            updated["interfaces"]["root_bond_pa"] *= .5
        elif key == "overrides":
            for card in updated[key].values():
                card["E_GPa"] *= .5
        else:
            updated[key] *= .5
        yield key, Setup.model_validate(updated)
    if supports is not None:
        yield "restraint", Setup.model_validate(dict(raw, supports=supports))


def summary(report):
    parts = report["parts"]
    key = max(parts, key=lambda name: parts[name]["peak_von_mises_pa"])
    return dict(max_displacement_m=report["max_displacement_m"], peak_part=key,
                peak_von_mises_pa=parts[key]["peak_von_mises_pa"],
                strain_energy_j=report["strain_energy_j"], reaction=report["reaction"],
                relative_errors=report["relative_errors"])


def inspect(view, *, supports=None, progress=print):
    """Perturb stiffness only. Density, geometry and pressure cannot be changed here."""
    data = view["preview"]["data"]
    setup = Setup.model_validate(data["setup"])
    kit = read_kit(view["root"]/"kit")
    x, t, bodies = view["x"], view["cells"], data["bodies"]
    load = view["applied"]
    baseline = summary(view["report"])
    result = {}
    for key, trial in variations(setup, supports):
        progress("Checking "+key)
        cards = materials(kit, trial)
        H, k, groups, fixed = joints(x, bodies, kit, trial, cells=t)
        if key == "bond_modulus_pa" and not any(g["kind"] == "adhesive" for g in groups):
            continue
        if key == "fastener_n_m" and not any(g["kind"] in ("drilled", "scheduled", "bearing") for g in groups):
            continue
        matrix = tangent(x, t, bodies, cards, H, k)
        u = _solution(matrix, load, fixed, x, t, bodies, cards)
        report, _ = check(x, t, bodies, cards, trial, H, k, groups, fixed, matrix, load, u)
        # For fixed loads, reducing positive stiffness or releasing a subset
        # of constraints cannot reduce compliance.
        if (np.isin(fixed, view["fixed"]).all() and
                report["strain_energy_j"] < baseline["strain_energy_j"]*(1-1.e-5)):
            raise ValueError(f"Unexpected compliance decrease for {key}.")
        item = summary(report)
        item.update(fixed_nodes=len(fixed), variation=trial.model_dump(mode="json")[key if key != "restraint" else "supports"])
        result[key] = item
        del matrix
    return dict(baseline=baseline, trials=result, stiffness_multiplier=.5)


def seat_locations(view):
    """Collect supplemental seat points in the installed frame, independent of node IDs."""
    from scipy.spatial import cKDTree
    from .fitted_links import seat_points
    data = view["preview"]["data"]
    x = view["x"]
    ids = {b["name"]: np.arange(b["start"], b.get("corner_end", b["end"])) for b in data["bodies"]}
    points = {}
    for pair in Setup.model_validate(data["setup"]).seats:
        a, b = pair.a, pair.b
        points[a, b] = seat_points(x, ids[a], ids[b], cKDTree(x[ids[b]]), pair.search_mm*.001)
    return points


def fixed_seats(view, sites):
    """Counterfactual on the current mesh using the first study's physical seat samples."""
    data = view["preview"]["data"]
    config = Setup.model_validate(data["setup"])
    if not sites or set(sites) != {(s.a, s.b) for s in config.seats}:
        raise ValueError("Provide matching supplemental seat pairs in each study.")
    kit = read_kit(view["root"]/"kit")
    x, t, bodies = view["x"], view["cells"], data["bodies"]
    H, k, groups, fixed = joints(x, bodies, kit, config, reference_sites=sites, cells=t)
    cards = materials(kit, config)
    matrix = tangent(x, t, bodies, cards, H, k)
    u = _solution(matrix, view["applied"], fixed, x, t, bodies, cards)
    report, _ = check(x, t, bodies, cards, config, H, k, groups, fixed, matrix, view["applied"], u)
    return summary(report)


def pressure_trial(view, source, *, progress=print):
    """Change only the retained pressure evidence and keep every structural DOF fixed in space."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from .fitted_flight import capture
    from .fitted_resultants import compare_history
    from .fitted_study import _loads

    data = view["preview"]["data"]
    config = Setup.model_validate(data["setup"])
    if config.flight is None:
        raise ValueError("Select an installed flight with original pressure evidence.")
    x, t, bodies = view["x"], view["cells"], data["bodies"]
    cards, H, k = view["operators"]
    progress("Checking alternate pressure on the unchanged structural grid")
    with TemporaryDirectory(prefix="anvil-alternate-flow-") as tmp:
        root = Path(tmp)
        capture(source, root, config.flight)
        kit = read_kit(view["root"]/"kit")
        if kit["step_sha256"] != config.reviewed_step_sha256:
            raise ValueError("The structural kit changed during pressure sensitivity.")
        f, audit = _loads(root, config, x, t, bodies, cards, kit)
        history = compare_history(root, audit["whisper"])
    if ([p["packet_sha256"] for p in audit["whisper"]] ==
            [p["packet_sha256"] for p in data["audit"]["sources"]["whisper"]]):
        raise ValueError("Select different pressure evidence for this sensitivity trial.")
    matrix = tangent(x, t, bodies, cards, H, k)
    u = _solution(matrix, f, view["fixed"], x, t, bodies, cards)
    report, _ = check(x, t, bodies, cards, config, H, k, data["audit"]["connectors"],
                      view["fixed"], matrix, f, u)
    return dict(nodes_sha256=data["nodes"], cells_sha256=data["cells"],
                sources=audit, applied=report["applied"], su2=history, **summary(report))


def coarsen(samples, limit=256):
    """Merge adjacent leaves from the HELIX spatial partition, retaining on-face sites."""
    if len(samples) <= limit:
        return samples
    representatives = []
    for block in np.array_split(np.asarray(samples), limit):
        xyz, weights = block[:, :3], block[:, 3]
        centroid = np.average(xyz, axis=0, weights=weights)
        point = xyz[np.argmin(np.linalg.norm(xyz-centroid, axis=1))]
        representatives.append([*point.tolist(), float(weights.sum())])
    return representatives


def bond_sampling(view):
    """Study the integration footprint while preserving the joint's net stiffness."""
    data = view["preview"]["data"]
    config = Setup.model_validate(data["setup"])
    if not config.distributed_bond:
        raise ValueError("Enable distributed adhesive before testing its spatial sampling.")
    kit = read_kit(view["root"]/"kit")
    samples = kit["bond_patches"]
    kit["bond_patches"] = {name: coarsen(sites) for name, sites in samples.items()}
    before, after = [sum(map(len, m.values())) for m in (samples, kit["bond_patches"])]
    if before == after:
        raise ValueError("No bond has more than 256 integration sites.")
    x, t, bodies = view["x"], view["cells"], data["bodies"]
    H, k, groups, fixed = joints(x, bodies, kit, config, cells=t)
    cards = materials(kit, config)
    matrix = tangent(x, t, bodies, cards, H, k)
    load = view["applied"]
    u = _solution(matrix, load, fixed, x, t, bodies, cards)
    report, _ = check(x, t, bodies, cards, config, H, k, groups, fixed, matrix, load, u)
    return dict(original_sites=before, coarse_sites=after, baseline=summary(view["report"]),
                trial=summary(report), preview_sha256=view["preview"]["sha256"])
