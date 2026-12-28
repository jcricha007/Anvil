"""Numerical verification of a replayed installed C3D4 or straight-sided C3D10 case in SI units."""
from hashlib import sha256
from itertools import combinations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .solids import EDGES, FACES, GAUSS
from .fitted_quadratic import MAX_NODES
from .fitted_case import Setup, digest, read_kit
from .fitted_resultants import compare_history


def topology(cells):
    """Require face connectivity. A single shared vertex is not a solid connection."""
    indices = FACES if cells.shape[1] == 10 else [f[:3] for f in FACES]
    faces = cells[:, indices].reshape(-1, len(indices[0]))
    a, b, c = faces[:, :3].astype(np.int64).T
    direction = (a-b)*(b-c)*(c-a) > 0
    corners = np.sort(faces[:, :3], axis=1)
    radix = int(faces.max())+1
    if radix > MAX_NODES or faces.min() < 0:
        raise ValueError("Installed face index out of bounds.")
    key = (corners[:, 0].astype(np.int64)*radix+corners[:, 1])*radix+corners[:, 2]
    order = np.argsort(key)
    adjacent = np.diff(key[order]) == 0
    if np.any(adjacent[:-1] & adjacent[1:]):
        raise ValueError("A tetrahedral face has more than two neighbours.")
    left, right = order[:-1][adjacent], order[1:][adjacent]
    if np.any(direction[left] == direction[right]):
        raise ValueError("Duplicate or overlapping tetrahedra share a face with equal winding.")
    count = len(cells)
    graph = coo_matrix((np.ones(len(left)), (left//4, right//4)), shape=(count, count))
    if connected_components(graph, directed=False, return_labels=False) != 1:
        raise ValueError("A part has disconnected volumes or only edge or point contact.")
    surface = np.ones(len(faces), dtype=bool)
    surface[left] = surface[right] = False
    nodes = np.zeros(radix, dtype=bool)
    nodes[faces[surface]] = True
    return int(surface.sum()), int(nodes.sum()), nodes[cells].all(axis=1)


def mean_ratio(points):
    det = np.linalg.det(points[:, 1:4]-points[:, :1])
    if not np.isfinite(det).all() or np.any(det <= 0.):
        raise ValueError("Nonpositive or nonfinite mesh Jacobian.")
    total = sum(((points[:, i]-points[:, j])**2).sum(axis=1) for i, j in combinations(range(4), 2))
    return 12*(det/2)**(2./3)/total


def element_fields(points, u, card):
    """Derive gradients by opposite-face cross products, independently of K."""
    a, b, c = (points[:, 1:4]-points[:, :1]).transpose(1, 0, 2)
    normals = np.stack([np.cross(b, c), np.cross(c, a), np.cross(a, b)], axis=1)
    det = np.einsum("ij,ij->i", a, normals[:, 0])
    if not np.isfinite(det).all() or np.any(det <= 0.):
        raise ValueError("Nonpositive or nonfinite verification Jacobian.")
    lengths2 = np.stack([((points[:, i]-points[:, j])**2).sum(axis=1)
                         for i, j in combinations(range(4), 2)], axis=1)
    shape = 12*(det/2)**(2./3)/lengths2.sum(axis=1)
    E, nu = card.E_GPa*1.e9, card.nu
    bulk, G = E/(3*(1-2*nu)), E/(2*(1+nu))
    basis = np.concatenate((-normals.sum(axis=1, keepdims=True), normals), axis=1)/det[:, None, None]
    energy, peak = np.zeros(len(det)), np.zeros(len(det))
    rule = GAUSS if points.shape[1] == 10 else (None,)
    for point in rule:
        derivatives = basis
        if point is not None:
            corners = (4*point-1)[None, :, None]*basis
            edges = np.stack([4*(point[i]*basis[:, j]+point[j]*basis[:, i]) for i, j in EDGES], axis=1)
            derivatives = np.concatenate((corners, edges), axis=1)
        gradient = (u-u[:, :1]).transpose(0, 2, 1)@derivatives
        strain = (gradient+gradient.transpose(0, 2, 1))*.5
        dilatation = np.trace(strain, axis1=1, axis2=2)
        shear = strain-np.eye(3)*dilatation[:, None, None]/3
        dev2 = np.einsum("ijk,ijk->i", shear, shear)
        energy += (bulk*dilatation**2/2+G*dev2)*det/(6*len(rule))
        peak = np.maximum(peak, G*np.sqrt(6*dev2))
    return det/6, shape, lengths2.min(axis=1)**.5, energy, peak


def _balance(x, part, origin):
    forces = [np.asarray(part[n]["force_n"]) for n in ("applied", "reaction", "connectors")]
    moments = [np.asarray(part[n]["moment_nm"]) for n in ("applied", "reaction", "connectors")]
    centre = x.mean(axis=0)
    local = np.asarray(moments)-np.cross(centre-origin, forces)
    return dict(force_residual_n=float(np.linalg.norm(np.sum(forces, axis=0))),
                moment_residual_nm=float(np.linalg.norm(local.sum(axis=0))))


def _zones(kit):
    zones = {}
    contacts = {r["id"]: r for r in kit["contacts"]}
    for h in kit["holes"]:
        r = contacts[h["joint"]]
        point = np.array([float(h[k+"_mm"])*.001 for k in "xyz"])
        radius = float(h["hole_mm"])*.003
        members = [r["a"], r["contact_body"]]
        if r.get("fitting"):
            members.append(r["fitting"])
        for part in dict.fromkeys(members):
            zones.setdefault(part, []).append((h["joint"]+" #"+h["index"], point, radius))
    return zones


def _zone_data(zones, centres, volume, stress, vertices=None):
    result = {}
    for name, location, radius in zones:
        member = np.linalg.norm(centres-location, axis=1) <= radius
        item = dict(centre_m=location.tolist(), radius_m=radius, cells=int(member.sum()),
                    sampled_volume_m3=float(volume[member].sum()))
        if member.any():
            if vertices is not None:
                corners = vertices[member, :4]
                lengths = np.linalg.norm(corners[:, [a for a, b in EDGES]]-corners[:, [b for a, b in EDGES]], axis=2)
                item["median_edge_m"] = float(np.median(lengths))
            item.update(peak_pa=float(stress[member].max()),
                        rms_pa=float(np.sqrt(np.average(stress[member]**2, weights=volume[member]))))
        result[name] = item
    return result


def identity(view):
    data = view["preview"]["data"]
    case = Setup.model_validate(data["setup"]).model_dump(mode="json")
    for key in ("size_mm", "element_type", "refinement", "skin_probe", "case_name", "focus"):
        case.pop(key)
    return digest(dict(case=case, pressures=[
        item["packet_sha256"] for item in data["audit"]["sources"].get("whisper", [])]))


def inspect(view, anchors=None):
    """All input arrays and the original load reconstruction must pass study() first."""
    if "report" not in view or "operators" not in view:
        raise ValueError("Verification requires a replayed, solved assembly and its operators.")
    data = view["preview"]["data"]
    config = Setup.model_validate(data["setup"])
    kit = read_kit(view["root"]/"kit")
    if kit["step_sha256"] != config.reviewed_step_sha256:
        raise ValueError("Structural kit changed during verification.")
    x, t, u = view["x"], view["cells"], view["u"]
    cards, H, k = view["operators"]
    report = view["report"]
    zones = _zones(kit)
    mass = cad_mass = energy = stress_error = 0.
    moment, cad_moment = np.zeros(3), np.zeros(3)
    parents = sha256()
    ratios, parts = [], {}
    for part, body in zip(kit["parts"], data["bodies"], strict=True):
        name = body["name"]
        section = slice(body["first"], body["stop"])
        nodes = slice(body["start"], body["end"])
        points, cells = x[nodes], t[section]
        faces, exterior_nodes, outside = topology(cells)
        card = cards[name]
        volume, shape, edges, strain, vm = element_fields(x[cells], u[cells], card)
        ratios.append(shape)
        end = body.get("corner_end", body["end"])
        parents.update(np.array([end-body["start"], len(cells)], dtype="<i8").tobytes())
        parents.update(x[body["start"]:end].astype("<f8", copy=False).tobytes())
        parents.update((cells[:, :4]-body["start"]).astype("<i4", copy=False).tobytes())
        centres = x[cells[:, :4]].mean(axis=1)
        rho = card.density_kg_m3
        m = float(volume.sum()*rho)
        ref = float(part["volume_mm3"]*1.e-9*rho)
        mass += m
        cad_mass += ref
        moment += (centres.T@volume)*rho
        cg = np.asarray(part["centroid_mm"])*.001
        cad_moment += ref*cg
        energy += float(strain.sum())
        stress_error = max(stress_error, float(np.abs(view["stress"][section]-vm).max()))
        peak = int(vm.argmax())
        disp = np.linalg.norm(u[nodes], axis=1)
        tip = points[disp.argmax()] if anchors is None else np.asarray(anchors[name])
        distances = np.linalg.norm(points-tip, axis=1)
        ix = int(distances.argmin())
        if body["name"] != part["name"] or not (np.isfinite(shape).all() and np.isfinite(vm).all()):
            raise ValueError("Invalid part assignment or element fields.")
        parts[name] = dict(cells=len(cells), faces=faces, mass_kg=m, cad_mass_kg=ref,
            target_size_m=body.get("size_mm", config.size_mm)*.001, min_edge_m=float(edges.min()),
            interior_nodes=len(points)-exterior_nodes, boundary_only_volume_fraction=float(volume[outside].sum()/volume.sum()),
            mean_ratio_min=float(shape.min()), mean_ratio_p01=float(np.quantile(shape, .01)),
            mesh_cg_error_m=float(np.linalg.norm(centres.T@volume/volume.sum()-cg)),
            peak_von_mises_pa=float(vm[peak]), peak_centre_m=centres[peak].tolist(),
            peak_element=int(body["first"]+peak), peak_shape=float(shape[peak]),
            peak_edge_m=float(max(np.linalg.norm(x[cells[peak, i]]-x[cells[peak, j]])
                                  for i, j in combinations(range(4), 2))),
            strain_energy_j=float(strain.sum()), max_displacement_m=float(disp.max()),
            probe_m=tip.tolist(), probe_offset_m=float(distances[ix]),
            probe_displacement_m=u[nodes][ix].tolist() if distances[ix] <= 1.e-9 else None,
            holes=_zone_data(zones[name], centres, volume, vm, x[cells[:, :4]]) if name in zones else {},
            **_balance(points, report["parts"][name], config.origin_m))
    from .fitted_bearing import split
    H, bolts = split(H)
    slip = H@u
    connector = float(np.dot(k, np.einsum("ij,ij->i", slip, slip))*.5)
    for bolt in bolts:
        relative, forces = bolt.response(u)
        from .fitted_interfaces import ElasticMount
        if isinstance(bolt, ElasticMount):
            connector += float(bolt.weights@np.sum(relative**2, axis=1))*.5
            bolt.reactions(x, u, config.origin_m)
            continue
        # Recover spring work from scalar radial and axial projections.
        s = bolt.members
        k_bolt = config.fastener_n_m
        for member in s.values():
            sl = slice(member["first"], member["first"]+member["count"])
            radial = (relative[sl]*bolt.radial[sl]).sum(axis=1)
            axial = relative[sl]@bolt.axis
            connector += k_bolt*float(np.average(2*radial**2+axial**2, weights=bolt.area[sl]))
        if np.linalg.norm(bolt.modes.reshape(-1, 5).T@forces.ravel()) > 1.e-7*max(1., np.linalg.norm(forces)):
            raise ValueError("Unbalanced fastener "+bolt.label)
    external = float(np.sum(view["applied"]*u)*.5)
    energy_error = abs(energy+connector-external)/external
    peak_name = max(parts, key=lambda n: parts[n]["peak_von_mises_pa"])
    peak_stress = parts[peak_name]["peak_von_mises_pa"]
    vm_error = stress_error/max(peak_stress, 1.e-12)
    if not (energy_error <= 1.e-5 and vm_error <= 1.e-7):
        raise ValueError(f"Energy or stress recovery mismatch ({energy_error:g}, {vm_error:g}).")
    ratios = np.concatenate(ratios)
    sources = data["audit"]["sources"]
    cad_cg, mesh_cg = cad_moment/cad_mass, moment/mass
    return dict(case_sha256=identity(view), preview_sha256=view["preview"]["sha256"],
        element_type=config.element_type, parent_sha256=parents.hexdigest(),
        focus=config.model_dump(mode="json")["focus"],
        refinement=config.model_dump(mode="json")["refinement"],
        skin_probe=config.model_dump(mode="json")["skin_probe"], wall_check=data["audit"].get("skin_probe"),
        size_mm=config.size_mm, nodes=len(x), cells=len(t), members=parts,
        cad_mass_kg=cad_mass, mesh_mass_kg=mass, cad_cg_m=cad_cg.tolist(), mesh_cg_m=mesh_cg.tolist(),
        cg_offset_m=float(np.linalg.norm(cad_cg-mesh_cg)), worst_volume_error=data["audit"]["worst_volume_error"],
        min_mean_ratio=float(ratios.min()), p01_mean_ratio=float(np.quantile(ratios, .01)),
        volume_energy_j=energy, connector_energy_j=connector, external_work_j=external,
        relative_energy_error=energy_error, relative_stress_error=vm_error,
        relative_equilibrium_errors=report["relative_errors"], override_count=len(config.overrides),
        assumed_seats=len(config.seats), fixed_nodes=len(view["fixed"]),
        applied=report["applied"], reaction=report["reaction"], pressure=sources.get("whisper", []),
        su2=compare_history(view["root"], sources.get("whisper", [])),
        peak_part=peak_name, max_displacement_m=report["max_displacement_m"],
        peak_von_mises_pa=peak_stress, peak_centre_m=parts[peak_name]["peak_centre_m"],
        max_part_force_residual_n=max(p["force_residual_n"] for p in parts.values()),
        max_part_moment_residual_nm=max(p["moment_residual_nm"] for p in parts.values()))


def refinement_step(coarse, fine):
    """Change only one of global size, local sizing or interpolation order."""
    a, b = coarse.get("refinement"), fine.get("refinement")
    x, y = coarse.get("element_type", "C3D4"), fine.get("element_type", "C3D4")
    h, k = coarse["size_mm"], fine["size_mm"]
    p, q = coarse.get("skin_probe"), fine.get("skin_probe")
    c, d = coarse.get("focus"), fine.get("focus")
    if c != d:
        if (d and h == k and x == y and a == b and p == q and
                (not c or (dict(c, target_mm=d["target_mm"]) == d and c["target_mm"] > d["target_mm"]))):
            return "peak"
        raise ValueError("Keep the peak location and radius fixed, reducing only the target size.")
    if p != q:
        if h == k and x == y and a == b and q and (not p or (
                dict(p, intervals=q["intervals"]) == q and p["intervals"] < q["intervals"])):
            return "skin"
        raise ValueError("Hold the through-wall probe fixed and tighten one setting at a time.")
    if x != y:
        if (x, y) == ("C3D4", "C3D10") and h == k and a == b:
            return "order"
    elif h > k and a == b:
        return "global"
    elif h == k and b and a != b:
        a = a or {}
        smaller = False
        for region in ("root", "bore"):
            target, radius = region+"_mm", region+"_radius_mm"
            if a.get(target) and (a.get(radius) != b.get(radius) or not b.get(target)
                                  or a[target] < b[target]):
                break
            smaller |= (a.get(target) or h) > (b.get(target) or h)
        else:
            if smaller:
                return "local"
    raise ValueError("Refine one mesh setting at a time. Keep the same STEP, installation and load case.")


def successive(coarse, fine):
    step = refinement_step(coarse, fine)
    if (coarse["case_sha256"] != fine["case_sha256"] or coarse["members"].keys() != fine["members"].keys()):
        raise ValueError("Use identical loading and installation.")
    if step == "order":
        if (coarse["cells"] != fine["cells"] or coarse["nodes"] >= fine["nodes"]
                or not coarse.get("parent_sha256") or coarse["parent_sha256"] != fine.get("parent_sha256")):
            raise ValueError("Change order on the identical parent tetrahedra.")
    elif coarse["cells"] >= fine["cells"]:
        raise ValueError("The smaller target size did not increase the tetrahedron count.")

    def change(key):
        a, b = coarse[key], fine[key]
        return abs(a-b)/abs(b) if b else None

    values = {k: change(k) for k in ("max_displacement_m", "peak_von_mises_pa", "external_work_j", "mesh_mass_kg")}
    values.update(step=step, coarse_mm=coarse["size_mm"], fine_mm=fine["size_mm"],
                  peak_changed_part=coarse["peak_part"] != fine["peak_part"],
                  peak_shift_m=float(np.linalg.norm(np.subtract(coarse["peak_centre_m"], fine["peak_centre_m"]))),
                  delta_reaction_n=np.subtract(fine["reaction"]["force_n"], coarse["reaction"]["force_n"]).tolist(),
                  non_increasing_parts=[n for n, p in fine["members"].items()
                                        if step != "order" and p["cells"] <= coarse["members"][n]["cells"]])
    return values


def series(paths, *, calculix=False, sensitivity=False, supports=None, fixed_seats=False,
           alternative_pressure=None, bond_sampling=False, progress=print):
    """Process one retained mesh at a time, from coarse to fine."""
    from .fitted_study import study
    rows, changes, probes, sites = [], [], None, None
    for path in paths:
        view = study(path, include_operators=True, progress=progress)
        if rows and identity(view) != rows[0]["case_sha256"]:
            raise ValueError("Different STEP, load, evidence or setting in this mesh series.")
        row = inspect(view, probes)
        if probes is None:
            probes = {k: p["probe_m"] for k, p in row["members"].items()}
        if rows:
            changes.append(successive(rows[-1], row))
        if fixed_seats:
            from .fitted_sensitivity import fixed_seats as hold, seat_locations, summary
            if sites is None:
                sites = seat_locations(view)
                if not sites:
                    raise ValueError("There are no supplemental seats to hold fixed.")
                row["fixed_seats"] = summary(view["report"])
            else:
                progress("Solving with the first mesh's physical seat locations")
                row["fixed_seats"] = hold(view, sites)
            row["fixed_seats"]["reference_preview_sha256"] = (rows or [row])[0]["preview_sha256"]
        if calculix:
            from .fitted_crosscheck import run
            progress("Solving the same equations in CalculiX")
            row["crosscheck"] = run(view)
        if alternative_pressure:
            from .fitted_sensitivity import pressure_trial
            row["alternate_flight"] = pressure_trial(view, alternative_pressure, progress=progress)
        if bond_sampling:
            from .fitted_sensitivity import bond_sampling as trial
            progress("Checking the same joints with at most 256 adhesive samples per interface")
            row["bond_sampling"] = trial(view)
        if sensitivity:
            from .fitted_sensitivity import inspect as vary
            row["sensitivity"] = vary(view, supports=supports, progress=progress)
        rows.append(row)
        del view
    if not rows:
        raise ValueError("Select at least one solved study.")
    return dict(format="anvil-installed-verification-v1", studies=rows, changes_relative_to_finer=changes)


def main(argv=None):
    import argparse
    import json
    from pathlib import Path
    import gmsh  # Load before OCC in a fresh Windows process.

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("studies", type=Path, nargs="+", help="Solved installed directories, coarse first")
    parser.add_argument("--output", type=Path, required=True, help="New report JSON outside retained inputs")
    parser.add_argument("--calculix", action="store_true", help="Reassemble each mesh using ANVIL_CALCULIX_EXECUTABLE")
    parser.add_argument("--bond-sampling", action="store_true", help="Repeat distributed bonds at up to 256 sites each")
    parser.add_argument("--sensitivity", action="store_true", help="Halve each active stiffness group in turn")
    parser.add_argument("--alternative-supports", type=Path, help="JSON array of support definitions for an extra trial")
    parser.add_argument("--alternative-pressure", type=Path, help="Check separate WHISPER evidence on the same solid grid")
    parser.add_argument("--fixed-seats", action="store_true", help="Repeat later meshes with first-mesh seat samples")
    parser.add_argument("--benchmark", action="store_true", help="Check uniform extension and four pure bending meshes")
    args = parser.parse_args(argv)
    if (args.output.exists() or args.output.is_symlink()
            or any(args.output.resolve().is_relative_to(p.resolve()) for p in args.studies)):
        parser.error("Choose a new report outside the retained studies.")
    if args.alternative_pressure and args.output.resolve().is_relative_to(args.alternative_pressure.resolve()):
        parser.error("Save the report outside the alternate evidence.")
    supports = None
    if args.alternative_supports:
        if not args.sensitivity:
            parser.error("--alternative-supports requires --sensitivity")
        supports = json.loads(args.alternative_supports.read_bytes())
        if not isinstance(supports, list) or not supports:
            parser.error("Supply a non-empty list of alternative supports.")
    report = series(args.studies, calculix=args.calculix, sensitivity=args.sensitivity,
                    supports=supports, fixed_seats=args.fixed_seats, alternative_pressure=args.alternative_pressure,
                    bond_sampling=args.bond_sampling)
    if args.benchmark:
        from .fitted_benchmark import benchmark
        report["benchmarks"] = dict(extension=benchmark(2, False), bending=[benchmark(n) for n in (1, 2, 4, 8)])
        report["benchmarks"]["installed_quadratic"] = dict(
            extension=benchmark(2, False, quadratic=True), bending=benchmark(1, quadratic=True))
        if args.calculix:
            from .fitted_benchmark import quadratic_reference
            report["benchmarks"]["quadratic_bending"] = quadratic_reference()
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, allow_nan=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
