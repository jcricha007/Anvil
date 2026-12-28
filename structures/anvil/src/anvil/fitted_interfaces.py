"""Small-motion equipment constraints and installed connection diagnostics."""
import numpy as np
from pydantic import Field, FiniteFloat, StrictBool
from scipy.spatial import cKDTree

from .models import Record


class JointReview(Record):
    flexible_mounts: StrictBool = False
    root_bond_pa: FiniteFloat | None = Field(default=None, gt=0., le=1.e12)
    root_spread_mm: FiniteFloat | None = Field(default=None, gt=0., le=25.)
    preload_n: FiniteFloat | None = Field(default=None, ge=0., le=1.e9)
    friction: FiniteFloat = Field(default=0., ge=0., le=2.)
    service_radius_mm: FiniteFloat = Field(default=10., gt=0., le=500.)


class ElasticMount:
    """Eliminate one common rigid equipment pose against isotropic attachment springs.

    The fixed-base allocation is already in the load vector. Only the
    self-equilibrated correction due to moving supports belongs in K.
    """
    def __init__(self, x, nodes, weights, initial, name, patches, selections):
        self.label = name
        self.nodes = nodes
        self.weights = weights
        self.initial = initial
        self.patches = patches
        self.slices = []
        start = 0
        for ix in selections:
            self.slices.append(slice(start, start+len(ix)))
            start += len(ix)
        xyz = x[nodes]
        d = xyz-np.average(xyz, axis=0, weights=weights)
        span = np.linalg.norm(d, axis=1).max()
        if not span > 0:
            raise ValueError("Coincident equipment mount nodes.")
        self.modes = np.empty((len(nodes), 3, 6))
        self.modes[:, :, :3] = np.eye(3)
        for j, axis in enumerate(np.eye(3), 3):
            self.modes[:, :, j] = np.cross(axis, d/span)
        self.blocks = weights[:, None, None]*np.eye(3)
        self.coupling = weights[:, None, None]*self.modes
        self.core = self.modes.reshape(-1, 6).T@self.coupling.reshape(-1, 6)
        if not np.isfinite(self.core).all() or np.linalg.cond(self.core) > 1.e10:
            raise ValueError("Poorly conditioned mount stiffness for "+name)

    def response(self, u):
        trial = u[self.nodes]
        rhs = self.coupling.reshape(-1, 6).T@trial.ravel()
        slip = trial-self.modes@np.linalg.solve(self.core, rhs)
        return slip, self.weights[:, None]*slip

    def reactions(self, x, u, origin):
        from .fitted_elasticity import wrench
        _, correction = self.response(u)
        final = self.initial-correction
        if np.linalg.norm(self.modes.reshape(-1, 6).T@correction.ravel()) > 1.e-8*max(
                1., np.linalg.norm(final), np.linalg.norm(self.initial)):
            raise ValueError("Equipment redistribution lost force or moment on "+self.label)
        return dict(name=self.label, **wrench(x[self.nodes], final, origin), attachments=[
            dict(part=patch.part, **wrench(x[self.nodes[sl]], final[sl], origin),
                 peak_extension_m=float(np.max(np.linalg.norm(final[sl], axis=1)/self.weights[sl])))
            for sl, patch in zip(self.slices, self.patches, strict=True)])


def mount_links(x, cells, bodies, kit, setup):
    from .fitted_equipment import apply
    if not setup.equipment or cells is None:
        raise ValueError("Flexible equipment needs a reviewed multi-patch mount.")
    result = []
    apply(kit, setup, x, cells, bodies, np.zeros_like(x), elastic=result)
    if not result:
        raise ValueError("Flexible equipment needs at least one active multi-patch mount.")
    return result


def bore_screen(bolt, u, sides, options):
    """Compare linear bearing demand with recorded clearance and an optional clamp budget."""
    slip, _ = bolt.response(u)
    result = {}
    for name, m in bolt.members.items():
        cut = slice(m["first"], m["first"]+m["count"])
        closing = np.maximum(0., -np.einsum("ij,ij->i", slip[cut], bolt.radial[cut]))
        force = np.asarray(sides[name]["force_n"])
        axial = float(force@bolt.axis)
        shear = float(np.linalg.norm(force-axial*bolt.axis))
        row = dict(shear_n=shear, radial_clearance_mm=bolt.clearance_mm,
                   peak_closure_mm=float(closing.max()*1000.))
        if bolt.clearance_mm is not None:
            row["fraction_closing_gap"] = float(np.average(1000.*closing >= bolt.clearance_mm,
                                                            weights=bolt.area[cut]))
        if options.preload_n is not None:
            remaining = max(0., options.preload_n-abs(axial))
            row.update(remaining_clamp_n=remaining, friction_capacity_n=remaining*options.friction,
                       slip_demand_excess_n=max(0., shear-remaining*options.friction))
        result[name] = row
    return result


def paths(kit, bodies, groups, points, supports, options, x):
    """Check local restraint and distances to a support. Graph reachability alone misses hinges."""
    fixed = {s.part for s in supports}
    graph = {b["name"]: set() for b in bodies}
    samples = {name: [] for name in graph}
    bearings = {name: 0 for name in graph}
    hatches = {b["name"]: cKDTree(x[b["start"]:b["end"]]) for b in bodies if b["role"] == "hatch"}
    nearby = []
    for joint, sites in zip(groups, points, strict=True):
        names = list(joint.get("members") or [joint["a"], joint["b"]])
        for name in names:
            graph[name].update(set(names)-{name})
            if joint["kind"] == "bearing":
                bearings[name] += 1
            else:
                samples[name].append(sites)
        for cut in kit.get("service", []):
            if cut["skin"] in names and cut["name"] not in names and cut["name"] in hatches:
                distance = float(hatches[cut["name"]].query(sites)[0].min()*1000)
                if distance <= options.service_radius_mm:
                    nearby.append(dict(hatch=cut["name"], joint=joint["label"], distance_mm=distance))
    distance = {name: 0 for name in fixed}
    queue = sorted(fixed)
    for name in queue:
        for other in sorted(graph[name]):
            if other not in distance:
                queue.append(other)
                distance[other] = distance[name]+1
    weak = []
    for name, patches in samples.items():
        if name in fixed:
            continue
        if not patches:
            if bearings[name] < 2:
                weak.append(name)
            continue
        p = np.vstack(patches)
        if not bearings[name] and np.linalg.matrix_rank(p-p.mean(axis=0), tol=1.e-9) < 2:
            weak.append(name)
    return dict(hops=distance, single_neighbour=sorted(n for n in graph if len(graph[n]) == 1 and n not in fixed),
                check_restraint=sorted(weak), nearby_hatches=nearby,
                review_openings=[c["name"] for c in kit.get("service", []) if c["name"] not in hatches])


def review_lines(audit, report=None):
    check = audit.get("load_paths")
    if not check:
        return []
    lines = ["Connection review", "Single adjacent member    "+(", ".join(check["single_neighbour"]) or "none"),
             "Check rotational restraint    "+(", ".join(check["check_restraint"]) or "none")]
    lines += [f'{r["hatch"]} near {r["joint"]}    {r["distance_mm"]:.4g} mm to a hatch node'
              for r in check["nearby_hatches"]]
    lines += ["Review opening in HELIX (no panel surface)    "+s for s in check["review_openings"]]
    for group in audit.get("connectors", []):
        if "footprint" in group:
            fp = group["footprint"]
            lines.append(f'{group["label"]}    assumed root spread {fp["min_radius_mm"]:.3g} to '
                         f'{fp["max_radius_mm"]:.3g} mm    {fp["samples"]} points    '
                         f'{fp["excluded_pairs"]} pairs skipped around bores')
    if report:
        for item in report.get("mount_reactions", []):
            lines.append("Moving supports / "+item["name"]+"    final attachment loads")
            for row in item["attachments"]:
                lines.append(f'{row["part"]}    {row["force_n"]} N    travel {row["peak_extension_m"]*1000:.5g} mm')
        for joint in report["connections"]:
            if "peak_bond_traction_pa" in joint:
                lines.append(f'{joint["label"]}   peak bond demand {joint["peak_bond_traction_pa"]*1.e-6:.5g} MPa')
            for member, demand in joint.get("bore_review", {}).items():
                lines.append(f'{joint["label"]}   {member}   linear clearance and preload screen   {demand}')
    return lines
