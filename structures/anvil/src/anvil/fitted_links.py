"""Work-conjugate interpolation and compliant joints between disjoint meshes."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix, vstack


def affine(x, ids, points, limit, *, tree=None):
    """Reproduce translations and rotations at a common physical point."""
    tree = tree or cKDTree(x[ids])
    points = np.asarray(points)
    if not len(points) or not np.isfinite(points).all():
        raise ValueError("Empty or nonfinite attachment locations.")
    rows, columns, weights = [], [], []
    pending = np.arange(len(points))
    for k in (8, 16, 32, 64, 128, 256, 512):
        k = min(k, len(ids))
        distance, local = tree.query(points[pending], k)
        if distance[:, 0].max() > limit:
            raise ValueError(f"Closest attachment node is {distance[:, 0].max()*1000:.3f} mm away.")
        nodes = ids[local]
        d = x[nodes]-points[pending, None]
        scale = np.maximum(distance[:, -1], 1.e-12)
        basis = np.ones((len(d), k, 4))
        basis[:, :, 1:] = d/scale[:, None, None]
        # Weighted minimum norm under sum(w)=1 and sum(w*x)=point.
        kernel = 1/(.08+(distance/scale[:, None])**2)
        w = np.linalg.pinv(basis*kernel[:, :, None], rcond=1.e-10)[:, 0, :]*kernel
        delta = np.linalg.norm((d*w[:, :, None]).sum(axis=1), axis=1)
        good = (delta < 1.e-10) & (abs(w.sum(axis=1)-1.) < 1.e-10) & (abs(w).sum(axis=1) < 6.)
        rows.append(np.repeat(pending[good], k))
        columns.append(nodes[good].ravel())
        weights.append(w[good].ravel())
        pending = pending[~good]
        if not len(pending):
            break
    if len(pending):
        raise ValueError(f"{len(pending)} sites lack a stable affine stencil. Refine the mesh or review the gap.")
    return csr_matrix((np.concatenate(weights), (np.concatenate(rows), np.concatenate(columns))),
                      shape=(len(points), len(x)))


def seat_points(x, ia, ib, tree, gap):
    # Use mutually local samples. Preserve a spread in both surface directions.
    d, j = tree.query(x[ia])
    mask = d <= gap
    if mask.sum() < 3:
        raise ValueError("Fewer than three seat samples in range. Review placement and mesh size.")
    points = (x[ia[mask]]+x[ib[j[mask]]])/2
    if len(points) > 64:
        used = [0]
        dist = np.full(len(points), np.inf)
        while len(used) < 64:
            dist = np.minimum(dist, np.sum((points-points[used[-1]])**2, axis=1))
            used.append(dist.argmax())
        points = points[used]
    if np.linalg.matrix_rank(points-points.mean(axis=0), tol=1.e-9) < 2:
        raise ValueError("Collinear seat points cannot transfer a torsional couple.")
    return points


def _ring(hole, centre):
    axis = np.array([float(hole["n"+k]) for k in "xyz"])
    if not np.isclose(np.linalg.norm(axis), 1.):
        raise ValueError("Invalid bore axis.")
    u = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    return centre+float(hole["hole_mm"])*.0005*np.array([u, -u, v, -v])


def adhesive_sites(kit, row, distributed):
    key = row["id"]
    if not distributed:
        return np.asarray(kit["patches"][key])
    if key not in kit.get("bond_patches", {}):
        raise ValueError("Re-export the HELIX STEP kit with distributed adhesive samples.")
    sites = np.asarray(kit["bond_patches"][key])
    # A hybrid connection transfers adhesive load only outside the drill footprint.
    for hole in kit["holes"]:
        if hole["joint"] == key:
            direction = np.array([float(hole["n"+k]) for k in "xyz"])
            centre = np.array([float(hole[k+"_mm"]) for k in "xyz"])*.001
            if not np.isclose(np.linalg.norm(direction), 1.):
                raise ValueError("Invalid drill axis for adhesive transfer.")
            radial = np.linalg.norm(np.cross(sites[:, :3]-centre, direction), axis=1)
            sites = sites[radial > float(hole["hole_mm"])*.0005]
    if not len(sites):
        raise ValueError(f"No remaining adhesive sites for {key}.")
    return sites


def joints(x, bodies, kit, setup, *, reference_sites=None, cells=None, review=None):
    from .fitted_bearing import Bolt, Connections, surfaces
    bolts, sites = [], []
    faces = surfaces(x, bodies, cells) if setup.distributed_bearing else None
    ids = {b["name"]: np.arange(b["start"], b["end"]) for b in bodies}
    trees = {n: cKDTree(x[ix]) for n, ix in ids.items()}
    groups, strength, operators = [], [], []
    graph = {n: set() for n in ids}
    remaining = dict(setup.face_patches)
    surfaces_by_member = {}

    def join(label, a, b, xyz, values, mode, limit=None, *, footprint=None):
        if a not in ids or b not in ids or a == b:
            raise ValueError(f"Unknown installed joint {label}.")
        limit = limit or .002*setup.size_mm
        patch = remaining.pop(label, None)
        try:
            if patch is not None:
                from .fitted_faces import pair
                xyz, left, right = pair(x, cells, bodies, a, b, mode, patch, xyz, surfaces_by_member)
                values = np.full(len(xyz), np.sum(values)/len(xyz))
            elif footprint is None:
                left, right = [affine(x, ids[n], xyz, limit, tree=trees[n]) for n in (a, b)]
            else:
                from .fitted_footprint import transfer
                pts, avg, _ = footprint
                left, right = [transfer(x, ids[n], pts, avg, limit, trees[n], xyz) for n in (a, b)]
        except ValueError as exc:
            raise ValueError(f"{label} / {exc}") from exc
        operators.append(left-right)
        if review is not None:
            sites.append(xyz)
        graph[a].add(b)
        graph[b].add(a)
        groups.append(dict(label=label, a=a, b=b, kind=mode, first=len(strength), count=len(values),
                           stiffness_n_m=float(sum(values))))
        if patch:
            groups[-1]["face_patch"] = patch.model_dump(mode="json")
        strength.extend(values)

    options = setup.interfaces
    root_override = options.root_bond_pa if options else None
    spread = options.root_spread_mm if options else None
    roots = 0
    for row in kit["contacts"]:
        key = row["id"]
        a, b = row["a"], row["contact_body"]
        if row["method"] in ("Bonded", "Hybrid"):
            if spread and row.get("kind") == "Wing root" and setup.distributed_bond:
                raise ValueError("Choose a root footprint or HELIX distributed adhesive separately.")
            patch = adhesive_sites(kit, row, setup.distributed_bond)
            area = float(row["area_mm2"])-int(row["fasteners"])*np.pi*(float(row["hole_mm"])/2)**2
            if area <= 0:
                raise ValueError("Nonpositive bonded area on "+key)
            modulus = setup.bond_modulus_pa
            footprint = None
            if row.get("kind") == "Wing root":
                roots += 1
                if root_override is not None:
                    modulus = root_override
                if spread:
                    from .fitted_footprint import root_samples
                    if row.get("gap_axis") != "Span Y":
                        raise ValueError("Root footprint requires a HELIX Span Y joint.")
                    holes = [h for h in kit["holes"] if h["joint"] == key]
                    footprint = root_samples(patch, area*1.e-6, spread, holes)
            total = modulus*area*.001/float(row["adhesive_mm"])
            custom = remaining.get(key)
            if custom and (row["method"] != "Bonded" or not custom.rectangle_mm or
                           not np.isclose(np.prod(custom.rectangle_mm), area, rtol=1.e-7, atol=1.e-12)):
                raise ValueError("A rectangular transfer requires the complete scheduled bond area.")
            join(key, a, b, patch[:, :3], total*patch[:, 3]/sum(patch[:, 3]), "adhesive", footprint=footprint)
            if footprint:
                groups[-1]["footprint"] = footprint[2]
            if options:
                groups[-1].update(area_m2=float(area)*1.e-6, bond_modulus_pa=modulus)
        if row["method"] in ("Fastened", "Hybrid"):
            holes = [h for h in kit["holes"] if h["joint"] == key]
            if not holes or len(holes) != int(row["fasteners"]):
                raise ValueError(f"Missing fasteners on {key}.")
            for h in holes:
                label = key+" #"+h["index"]
                if setup.distributed_bearing:
                    if cells is None or h["drilled"] != "True":
                        raise ValueError(f"{label} requires a machined bore and its installed mesh.")
                    bolt = Bolt(x, kit, row, h, faces, setup.fastener_n_m)
                    groups.append(dict(label=label, a=a, b=b, kind="bearing", first=len(strength), count=0,
                                       stiffness_n_m=setup.fastener_n_m, bolt=len(bolts), members=bolt.members))
                    bolts.append(bolt)
                    if review is not None:
                        sites.append(x[bolt.nodes])
                    for member in bolt.members:
                        if member != a:
                            graph[a].add(member)
                            graph[member].add(a)
                    continue
                ring = _ring(h, np.array([float(h[k+"_mm"]) for k in "xyz"])*.001)
                values = np.full(4, setup.fastener_n_m/4)
                mode = "drilled" if h["drilled"] == "True" else "scheduled"
                join(label, a, b, ring, values, mode)
                if row["fitting"]:
                    s, = [r for r in kit["bores"] if r["part"] == row["fitting"] and
                          r["joint"] == key and r["index"] == h["index"]]
                    ring = _ring(h, np.array([float(s[k+"_mm"]) for k in "xyz"])*.001)
                    join(label+" backing", b, row["fitting"], ring, values, "backing")
        if row["method"] not in ("Bonded", "Fastened", "Hybrid", "Unattached"):
            raise ValueError(f"Unsupported joint method on {key}.")

    # Select the same physical samples for linear and straight-sided quadratic meshes.
    corners = {b["name"]: np.arange(b["start"], b.get("corner_end", b["end"])) for b in bodies}
    scheduled = {frozenset((r["a"], r["contact_body"])) for r in kit["contacts"]}
    for seat in setup.seats:
        a, b = seat.a, seat.b
        if a not in ids or b not in ids or a == b or b in graph[a] or frozenset((a, b)) in scheduled:
            raise ValueError(f"Unknown, duplicate or conflicting seat {a} / {b}.")
        try:
            if reference_sites is None:
                ia, ib = corners[a], corners[b]
                points = seat_points(x, ia, ib, cKDTree(x[ib]), seat.search_mm*.001)
            else:
                points = np.asarray(reference_sites[(a, b)], dtype=float)
                if (points.ndim != 2 or points.shape[1] != 3 or not 3 <= len(points) <= 64
                        or not np.isfinite(points).all()
                        or np.linalg.matrix_rank(points-points[0], tol=1.e-9) < 2):
                    raise ValueError("Invalid reference seat locations.")
        except ValueError as exc:
            raise ValueError(f"{a} / {b} / {exc}") from exc
        join(a+" / "+b, a, b, points, np.full(len(points), seat.total_n_m/len(points)),
             "assumed locked seat", seat.search_mm*.001)

    if remaining:
        raise ValueError("Unknown face transfer joint. Check the exact connector labels.")
    fixed, reached = [], set()
    for mount in setup.supports:
        nodes = ids[mount.part]
        if mount.centre_mm is not None:
            nodes = nodes[np.linalg.norm(1000*x[nodes]-mount.centre_mm, axis=1) <= mount.radius_mm]
        if len(nodes) < 3 or np.linalg.matrix_rank(x[nodes]-x[nodes[0]], tol=1.e-9) < 2:
            raise ValueError("Each support needs three noncollinear nodes.")
        if setup.resolve_supports and set(fixed).intersection(nodes):
            raise ValueError("Overlapping supports do not have unique reactions.")
        fixed.extend(nodes)
        reached.add(mount.part)
    if setup.free_flight:
        reached.add(next(iter(graph)))  # Require one connected airframe, without clamping any node.
    todo = list(reached)
    while todo:
        extra = graph[todo.pop()]-reached
        todo.extend(extra)
        reached.update(extra)
    if set(graph)-reached:
        reason = "Disconnected free-flight members: " if setup.free_flight else "Bodies with no route to a support: "
        raise ValueError(reason+", ".join(sorted(set(graph)-reached)))
    if setup.distributed_bearing and not bolts:
        raise ValueError("Distributed bearing requires drilled fasteners.")
    if setup.distributed_bond and not any(g["kind"] == "adhesive" for g in groups):
        raise ValueError("Distributed adhesive requires bonded interfaces.")
    if (not strength and not bolts) or not np.isfinite(strength).all() or (strength and min(strength) <= 0):
        raise ValueError("No valid positive connector stiffness.")
    if (root_override is not None or spread is not None) and not roots:
        raise ValueError("No bonded wing-root interfaces to override.")
    if options:
        from .fitted_interfaces import mount_links, paths
        if review is not None:
            review.update(paths(kit, bodies, groups, sites, setup.supports, options, x))
        if options.flexible_mounts:
            bolts.extend(mount_links(x, cells, bodies, kit, setup))
    op = vstack(operators, format="csr") if operators else csr_matrix((0, len(x)))
    return (Connections(op, bolts) if bolts else op), np.array(strength), groups, np.unique(np.asarray(fixed, dtype=np.int64))
