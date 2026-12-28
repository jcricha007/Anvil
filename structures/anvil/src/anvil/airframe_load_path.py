"""Trace external wall loads through explicit solid bonds to internal mounts."""
from pathlib import Path
import json
import tempfile

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt

from .airframe_path_mesh import Vector
from .assemblies import BodyAcceleration, BondedAssemblyCase, assembly_topology, solve_assembly
from .assembly_archives import read_assembly_run
from .cfd_transfer import _digest, map_pressure
from .io import case_digest
from .models import Record
from .solids import SolidForce, SolidSurfaceLoad, applied_forces


class PathLoads(Record):
    region: str = "upper_wall"
    second_region: str | None = None
    second_pressure_pa: FiniteFloat | None = None
    spars: list[str] = Field(default_factory=lambda: ["main_spar"], min_length=1, max_length=7)
    mounts: list[str] = Field(default_factory=lambda: ["root_fitting"], min_length=1, max_length=7)
    pressure_pa: FiniteFloat | None = None  # None requires captured WHISPER evidence.
    max_distance_m: FiniteFloat = Field(default=.0005, gt=0, le=.05)
    acceleration: BodyAcceleration | None = None
    point_node: StrictInt | None = Field(default=None, ge=0)
    point_n: Vector = (0., 0., 0.)


def check_route(case, loads):
    if case.surface_loads or case.forces or case.body_acceleration:
        raise ValueError("Start with an unloaded assembly to avoid applying any load twice.")
    topology = assembly_topology(case)
    wall = case.mesh.face_regions.get(loads.region)
    if not wall:
        raise ValueError("Select an exterior skin region on the structural assembly.")
    names = [b.name for b in case.bodies]
    if loads.second_region:
        second = case.mesh.face_regions.get(loads.second_region)
        if not second or set(wall).intersection(second):
            raise ValueError("Choose two distinct, non-overlapping skin regions.")
        wall = wall + second
    skins = {names[topology["owners"][e]] for e, _ in wall}
    spars, mounts = set(loads.spars), set(loads.mounts)
    if (not (spars | mounts) <= set(names) or spars & mounts or (spars | mounts) & skins
            or len(spars) != len(loads.spars) or len(mounts) != len(loads.mounts)):
        raise ValueError("Choose distinct skin, spar and internal mount bodies by exact name.")
    fixed = {support.node for support in case.supports}
    bearing = {names[i] for i, nodes in enumerate(topology["body_nodes"]) if nodes & fixed}
    if bearing != mounts:
        raise ValueError("Restrain only the named internal mounts, with support on each mount.")
    # Remove spar bodies. Any remaining skin-to-support route bypasses the
    # proposed load path. Require every loaded skin to pass the same test.
    graph = {name: set() for name in names}
    for bond in case.bonds:
        graph[bond.body_a].add(bond.body_b)
        graph[bond.body_b].add(bond.body_a)
    seen, pending = set(), list(skins)
    while pending:
        node = pending.pop()
        if node in seen or node in spars:
            continue
        seen.add(node)
        pending.extend(graph[node] - seen)
    if seen & mounts:
        raise ValueError("A direct connection bypasses the named spars. Review the joints.")
    joint_nodes = {i for b in topology["bonds"] for i in b["nodes"]}
    if any(joint_nodes.intersection(case.mesh.region_nodes(r))
           for r in (loads.region, loads.second_region) if r):
        raise ValueError("Select an outer skin region separate from the bonded interfaces.")
    if any(loads.point_n):
        if (loads.point_node is None or loads.point_node >= len(case.mesh.nodes)
                or loads.point_node in joint_nodes or loads.point_node in fixed):
            raise ValueError("Choose a free, non-interface node for the point force.")
    elif loads.point_node is not None:
        raise ValueError("A selected point node needs a nonzero force.")
    return dict(skins=sorted(skins), spars=sorted(spars), mounts=sorted(mounts))


def prepare_path(assembly, settings, packet=None, *, second_packet=None, checkpoint=lambda: None):
    """Apply external pressure, consistent inertia and a point force to a fresh case."""
    checkpoint()
    base = BondedAssemblyCase.validated(assembly)
    loads = PathLoads.model_validate(settings)
    route = check_route(base, loads)
    forces = np.zeros((len(base.mesh.nodes), 3))
    surface, wall_forces = [], {}
    if not loads.second_region and (second_packet is not None or loads.second_pressure_pa is not None):
        raise ValueError("Specify a second wall for the second pressure.")
    if packet is not None:
        if loads.pressure_pa is not None or loads.second_pressure_pa is not None:
            raise ValueError("Use either uniform or WHISPER pressure.")
        pairs = [(loads.region, packet)]
        if loads.second_region:
            keys = ("source_execution_sha256", "source_run_id", "frame_sha256", "frame",
                    "reference_pressure_pa", "source_capsule_receipt_sha256")
            if (not second_packet or not packet.get("source_execution_sha256")
                    or any(packet.get(k) != second_packet.get(k) for k in keys)
                    or packet["marker"] == second_packet["marker"]):
                raise ValueError("Select distinct walls from the same verified CFD run and reference.")
            pairs.append((loads.second_region, second_packet))
        audit = {}
        for region, evidence in pairs:
            mapped, audit[region] = map_pressure(evidence, base.mechanical_case(), region,
                mapping_options=dict(max_distance_m=loads.max_distance_m), checkpoint=checkpoint)
            wall_forces[region] = np.sum([f.force_n for f in mapped.forces], axis=0).tolist() if mapped.forces else [0., 0., 0.]
            for f in mapped.forces:
                forces[f.node] += f.force_n
        wall = forces.copy()
    else:
        if second_packet is not None or not loads.pressure_pa:
            raise ValueError("Supply a nonzero pressure or verified WHISPER evidence.")
        surface = [SolidSurfaceLoad(region=loads.region, pressure_pa=loads.pressure_pa)]
        if loads.second_region:
            if not loads.second_pressure_pa:
                raise ValueError("Specify a nonzero second wall pressure.")
            surface.append(SolidSurfaceLoad(region=loads.second_region, pressure_pa=loads.second_pressure_pa))
        wall = np.zeros_like(forces)
        for s in surface:
            nodal = applied_forces(base.mechanical_case().model_copy(update={"surface_loads": [s]}))
            wall_forces[s.region] = nodal.sum(axis=0).tolist()
            wall += nodal
        audit = {s.region: dict(uniform_pressure_pa=s.pressure_pa) for s in surface}
    if not np.isfinite(wall).all() or not np.any(wall):
        raise ValueError("No aerodynamic load reached the selected skin.")
    checkpoint()
    if loads.acceleration:
        forces += loads.acceleration.contributions(base).sum(axis=0)
    if loads.point_node is not None:
        forces[loads.point_node] += loads.point_n
    data = base.model_dump(mode="json")
    data.update(surface_loads=surface, body_acceleration=loads.acceleration,
                forces=[SolidForce(node=i, force_n=tuple(f)) for i, f in enumerate(forces) if np.any(f)])
    provenance = data["mesh"]["provenance"]
    if "airframe_path" in provenance:
        raise ValueError("Choose the original, unloaded assembly.")
    provenance["airframe_path"] = dict(version=1, base_sha256=case_digest(base),
        loads=loads.model_dump(mode="json"), route=route, pressure_sha256=_digest(packet) if packet else None,
        second_pressure_sha256=_digest(second_packet) if second_packet else None)
    case = BondedAssemblyCase.model_validate(data)
    total = applied_forces(case)
    origin = np.asarray(case.mesh.nodes).mean(axis=0)
    arm = np.asarray(case.mesh.nodes) - origin
    return case, dict(transfer=audit, route=route, wall_forces_n=wall_forces, wall_force_n=wall.sum(axis=0).tolist(),
                      wall_moment_nm=np.cross(arm, wall).sum(axis=0).tolist(),
                      applied_force_n=total.sum(axis=0).tolist(), moment_origin_m=origin.tolist(),
                      applied_moment_nm=np.cross(arm, total).sum(axis=0).tolist(),
                      case_sha256=case_digest(case))


def capture_pressure(source, target, marker, reference, checkpoint):
    from whisper.pressure_exchange import export_pressure, inspect_pressure
    from whisper.models import ConvergenceCriteria
    source = Path(source).absolute()
    if (source/"pressure.json").is_file():
        original = inspect_pressure(source, checkpoint=checkpoint)
        source = source/"source"
        marker, reference = original["marker"], original["reference_pressure_pa"]
        extra = dict(criteria=ConvergenceCriteria.model_validate(original["criteria"]),
                     allow_initially_converged=original["allow_initially_converged"])
    else:
        original, extra = None, {}
    packet = export_pressure(source, target, marker=marker, reference_pressure_pa=reference,
                             checkpoint=checkpoint, **extra)
    if original is not None and original != packet:
        raise ValueError("WHISPER evidence changed during capture.")
    return packet


def run_path(base, loads, output, *, source=None, marker="aircraft", reference=101325.,
             second_source=None, second_marker=None, executable=None, cancel_event=None, preview_sha256=None):
    """Preview first. A solve must reproduce the reviewed case and CFD identity."""
    def checkpoint():
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Airframe load path canceled.")
    checkpoint()
    output = Path(output).absolute()
    if any(s and output.resolve().is_relative_to(Path(s).resolve()) for s in (source, second_source)):
        raise ValueError("Save the structural study outside the CFD evidence.")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="path-preview-", dir=output) as tmp:
        bundle = Path(tmp)/"cfd"
        packet = capture_pressure(source, bundle, marker, reference, checkpoint) if source else None
        second = None
        if source and loads.second_region:
            second = capture_pressure(second_source or source, Path(tmp)/"second-cfd",
                                      second_marker, reference, checkpoint)
        case, audit = prepare_path(base, loads, packet, second_packet=second, checkpoint=checkpoint)
        if preview_sha256 is None:
            return dict(case=case, audit=audit)
        if preview_sha256 != audit["case_sha256"]:
            raise ValueError("Inputs changed. Preview the current assembly and loads again.")
        checkpoint()
        root = Path(tempfile.mkdtemp(prefix="airframe-path-", dir=output))
        if packet:
            bundle.rename(root/"cfd")
        if second:
            (Path(tmp)/"second-cfd").rename(root/"second-cfd")
        (root/"unloaded.json").write_text(base.model_dump_json(), encoding="utf-8")
        (root/"loads.json").write_text(loads.model_dump_json(), encoding="utf-8")
        (root/"transfer.json").write_text(json.dumps(audit, allow_nan=False), encoding="utf-8")
        solve_assembly(case, root, executable=executable, cancel_event=cancel_event)
        return read_path(root, checkpoint=checkpoint)


def read_path(directory, *, checkpoint=lambda: None):
    """Reconstruct the loads against the original solids before returning results."""
    from .solid_archives import _bytes
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Select a regular load path directory.")
    entries = list(root.iterdir())
    jobs = [p for p in entries if p.name.startswith("assembly-") and p.is_dir()]
    expected = {"unloaded.json", "loads.json", "transfer.json"}
    if (root/"cfd").is_dir():
        expected.add("cfd")
        if (root/"second-cfd").is_dir():
            expected.add("second-cfd")
    if (len(jobs) != 1 or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                             for p in entries) or {p.name for p in entries} != expected | {jobs[0].name}):
        raise ValueError("Select a complete airframe path with exactly one native assembly.")
    checkpoint()
    base = BondedAssemblyCase.model_validate_json(_bytes(root/"unloaded.json"))
    loads = PathLoads.model_validate_json(_bytes(root/"loads.json", 64*1024))
    packet = None
    if "cfd" in expected:
        from whisper.pressure_exchange import inspect_pressure
        packet = inspect_pressure(root/"cfd", checkpoint=checkpoint)
    second = None
    if "second-cfd" in expected:
        second = inspect_pressure(root/"second-cfd", checkpoint=checkpoint)
    case, audit = prepare_path(base, loads, packet, second_packet=second, checkpoint=checkpoint)
    if _digest(json.loads(_bytes(root/"transfer.json"))) != _digest(audit):
        raise ValueError("The pressure or load transfer audit changed.")
    checkpoint()
    native = read_assembly_run(jobs[0])
    if native["case"] != case or not native["result"]["passed"]:
        raise ValueError("The native assembly does not match the reconstructed load path.")
    checkpoint()
    return dict(case=case, audit=audit, native=native, directory=root)
