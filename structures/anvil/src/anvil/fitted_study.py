"""Create a portable, immutable load preview and verify the full solution on replay."""
from hashlib import sha256
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np

from .beam_archives import _bytes, _same
from .fitted_case import Setup, digest, materials, read_kit
from .fitted_elasticity import body_forces, check, solve, tangent, wrench
from .fitted_equipment import apply, validate_review
from .fitted_links import joints
from .fitted_mesh import generate, orient, regions
from .fitted_publish import publish_new
from .fitted_quadratic import MAX_NODES, upgrade, validate


def _save(path, value):
    raw = json.dumps(value, indent=2, allow_nan=False).encode()
    with path.open("xb") as stream:
        stream.write(raw)


def _write_array(folder, name, value):
    with (folder/name).open("xb") as f:
        np.save(f, value, allow_pickle=False)
    return sha256(_bytes(folder/name)).hexdigest()


def _array(root, name, pin, dtype, columns, limit):
    raw = _bytes(root/name, 48*1024**2)
    if sha256(raw).hexdigest() != pin:
        raise ValueError(f"Changed structural file {name}.")
    data = io.BytesIO(raw)
    if np.lib.format.read_magic(data) != (1, 0):
        raise ValueError("Expected NPY 1.0.")
    shape, fortran, kind = np.lib.format.read_array_header_1_0(data)
    if (fortran or len(shape) != 2 or kind != dtype or not 0 < shape[0] <= limit or
            shape[1] != columns or len(raw)-data.tell() != shape[0]*columns*kind.itemsize):
        raise ValueError(f"Invalid array shape for {name}.")
    return np.frombuffer(raw, dtype=kind, offset=data.tell()).reshape(shape).copy()


def _validate_mesh(x, t, bodies, kit):
    start = first = 0
    for b, part in zip(bodies, kit["parts"], strict=True):
        if (b["start"] != start or b["first"] != first or b["end"] > len(x) or b["stop"] > len(t)
                or any(b[key] != part[key] for key in ("name", "role", "parent"))):
            raise ValueError("Mesh body ownership changed.")
        points = x[start:b["end"]]
        cells = t[first:b["stop"]]-start
        if cells.shape[1] == 10:
            count = b["corner_end"]-start
            validate(points, cells, count)
            points = points[:count]
        elif "corner_end" in b:
            raise ValueError("Unexpected midside ownership on C3D4.")
        error = orient(points*1000, cells[:, :4], part["volume_mm3"])
        if (not np.isclose(error, b["volume_error"]) or
                not np.array_equal(cells+start, t[first:b["stop"]])):
            raise ValueError("Installed volume or element orientation changed.")
        start, first = b["end"], b["stop"]
    if (start, first) != (len(x), len(t)):
        raise ValueError("Unassigned installed nodes or elements.")


def _loads(root, setup, x, t, bodies, cards, kit, *, include_budget=False, apply_relief=True):
    centres = {} if include_budget else None
    load, masses = body_forces(x, t, bodies, cards, setup, centres=centres)
    audit = dict(body_and_distributed=wrench(x, load, setup.origin_m), mass_kg=sum(masses.values()))
    if setup.equipment is not None:
        audit["equipment"] = apply(kit, setup, x, t, bodies, load)
        audit["loaded_mass_kg"] = audit["mass_kg"]+audit["equipment"]["mass_kg"]
    if setup.flight:
        from .fitted_flight import combined
        load, audit["whisper"] = combined(root, setup, x, t, bodies, load)
    if setup.events:
        from .fitted_conditions import apply_events
        audit["events"] = apply_events(setup, x, t, bodies, load)
    if setup.free_flight and apply_relief:
        from .fitted_conditions import relieve
        load = relieve(setup, kit, x, t, bodies, cards, load, audit)
    if include_budget:
        from .fitted_maneuver import budget
        audit["load_budget"] = budget(setup, masses, centres, audit, wrench(x, load, setup.origin_m))
    return load, audit


def _prepare(root, setup, kit, x, t, bodies, *, include_budget=True):
    cards = materials(kit, setup)
    if t.shape[1] != (10 if setup.element_type == "C3D10" else 4):
        raise ValueError("Installed element order does not match the case.")
    _validate_mesh(x, t, bodies, kit)
    review = {} if setup.interfaces else None
    operator, k, connections, fixed = joints(x, bodies, kit, setup, cells=t, review=review)
    force, sources = _loads(root, setup, x, t, bodies, cards, kit, include_budget=include_budget)
    if setup.free_flight and setup.interfaces and setup.interfaces.flexible_mounts:
        from .fitted_interfaces import ElasticMount
        from .fitted_equipment import distribute
        correction = sources["relief"]
        items = {p["name"]: p for p in sources["equipment"]["applied"]}
        for attachment in operator.bolts:
            if isinstance(attachment, ElasticMount):
                item = items[attachment.label]
                cg = np.asarray(item["cg_m"])
                accel = np.subtract(setup.gravity, correction["acceleration_m_s2"])-np.cross(
                    correction["angular_rad_s2"], cg-correction["cg_m"])
                attachment.initial = distribute(x[attachment.nodes], cg, item["mass_kg"]*accel, attachment.weights)
    if not np.isfinite(force).all() or not np.any(force):
        raise ValueError("A nonzero, finite load case is required.")
    audit = dict(parts=len(bodies), nodes=len(x), tetrahedra=len(t), fixed_nodes=len(fixed),
                 worst_volume_error=max(b["volume_error"] for b in bodies),
                 connector_sites=len(k)+sum(m["count"] for g in connections for m in g.get("members", {}).values()),
                 connectors=connections, sources=sources,
                 total=wrench(x, force, setup.origin_m), origin_m=setup.origin_m,
                 cards={n: c.model_dump() for n, c in cards.items()})
    if review is not None:
        audit["load_paths"] = review
    from .fitted_scene import member_loads
    audit["member_loads"] = member_loads(x, bodies, force, fixed, setup.origin_m)
    if setup.skin_probe:
        from .fitted_skin import verify
        audit["skin_probe"] = verify(x, t, bodies, setup.skin_probe)
    return audit, (cards, operator, k, connections, fixed, force)


def prepare(kit_dir, settings, output, *, pressure_source=None, progress=print):
    return _prepare_case(kit_dir, settings, output, pressure_source, progress, generate)


def _prepare_case(kit_dir, settings, output, pressure_source, progress, mesher):
    """The built-in reference uses a structured mesh and the same capture and replay."""
    setup = Setup.model_validate(settings)
    kit_dir, output = Path(kit_dir).absolute(), Path(output).absolute()
    if output.resolve().is_relative_to(kit_dir.resolve()):
        raise ValueError("Choose an output outside the HELIX kit.")
    if bool(setup.flight) != bool(pressure_source):
        raise ValueError("Select a WHISPER source exactly when pressure is enabled.")
    if pressure_source and output.resolve().is_relative_to(Path(pressure_source).resolve()):
        raise ValueError("Save the assembly study outside the pressure source.")
    output.mkdir(parents=True, exist_ok=True)
    target = output/("installed-"+uuid4().hex[:16])
    with TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp)/"preview"
        sources = root/"kit"
        sources.mkdir(parents=True)
        kit = read_kit(kit_dir, sources)
        validate_review(kit, setup.equipment)
        materials(kit, setup)
        if setup.flight:
            from .fitted_flight import capture
            progress("Capturing and verifying the WHISPER field")
            capture(pressure_source, root, setup.flight)
        fields = regions(kit, setup.refinement)
        if setup.focus:
            from .fitted_adaptive import add_focus
            add_focus(fields, setup.focus, kit["parts"], setup.size_mm)
        options = dict(local=fields) if fields else {}
        if setup.skin_probe:
            options["probe"] = setup.skin_probe
        x, t, bodies = mesher(sources, kit["parts"], setup.size_mm, progress, **options)
        if setup.element_type == "C3D10":
            progress("Inserting shared midside nodes per installed member")
            x, t, bodies = upgrade(x, t, bodies)
        audit, _ = _prepare(root, setup, kit, x, t, bodies)
        advanced = (setup.focus or setup.refinement or setup.element_type == "C3D10" or setup.skin_probe or
                    setup.distributed_bond or setup.distributed_bearing or setup.face_patches)
        kind = "anvil-installed-v2" if advanced else "anvil-installed-v1"
        data = dict(kind=kind, setup=setup.model_dump(mode="json"), bodies=bodies,
                    nodes=_write_array(root, "nodes.npy", x), cells=_write_array(root, "cells.npy", t),
                    audit=audit)
        if not setup.face_patches:
            data["setup"].pop("face_patches")
        if not setup.focus:
            data["setup"].pop("focus")
        if not setup.card_evidence:
            data["setup"].pop("card_evidence")
        if not setup.resolve_supports:
            data["setup"].pop("resolve_supports")
        if not setup.free_flight:
            data["setup"].pop("free_flight")
        if not setup.events:
            data["setup"].pop("events")
        if not setup.interfaces:
            data["setup"].pop("interfaces")
        if setup.equipment is None:
            data["setup"].pop("equipment")  # Preserve comparability with previous studies.
        pin = digest(data)
        _save(root/"preview.json", dict(data=data, sha256=pin))
        publish_new(lambda: root.rename(target), target)
    return target, pin


def _read(root, pin=None):
    if root.is_symlink():
        raise ValueError("Select a local installed study.")
    preview = json.loads(_bytes(root/"preview.json", 32*1024**2))
    data = preview["data"]
    if (data["kind"] not in ("anvil-installed-v1", "anvil-installed-v2") or digest(data) != preview["sha256"] or
            pin is not None and pin != preview["sha256"]):
        raise ValueError("The reviewed preview changed.")
    setup = Setup.model_validate(data["setup"])
    kit = read_kit(root/"kit")
    if setup.focus:
        from .fitted_adaptive import add_focus
        add_focus(regions(kit, setup.refinement), setup.focus, kit["parts"], setup.size_mm)
    validate_review(kit, setup.equipment, legacy="equipment" not in data["setup"])
    quadratic = setup.element_type == "C3D10"
    if data["kind"] == "anvil-installed-v1" and (quadratic or setup.focus or setup.refinement or setup.skin_probe
            or setup.distributed_bond or setup.distributed_bearing or setup.face_patches):
        raise ValueError("Expected a second-generation installed study.")
    x = _array(root, "nodes.npy", data["nodes"], np.float64, 3, MAX_NODES if quadratic else 260000)
    t = _array(root, "cells.npy", data["cells"], np.int32, 10 if quadratic else 4, 800000)
    audit, model = _prepare(root, setup, kit, x, t, data["bodies"],
                            include_budget="case_name" in data["setup"])
    if "member_loads" not in data["audit"]:
        audit.pop("member_loads")  # Legacy previews predate the member resultants.
    if not _same(audit, data["audit"], absolute=1.e-10):
        raise ValueError("The submitted loading or mesh no longer matches the reviewed assembly.")
    return preview, setup, x, t, data["bodies"], model


def study(directory, *, solve_pin=None, progress=print, include_operators=False):
    root = Path(directory).absolute()
    preview, setup, x, t, bodies, model = _read(root, solve_pin)
    cards, links, k, groups, fixed, f = model
    result = root/"solution"
    if result.is_symlink() or (solve_pin is not None and result.exists()):
        raise ValueError("A solution already exists or is linked. Create a new preview.")
    view = dict(root=root, preview=preview, x=x, cells=t, fixed=fixed, applied=f)
    if not result.exists() and solve_pin is None:
        return view
    progress("Assembling the installed stiffness matrix")
    matrix = tangent(x, t, bodies, cards, links, k)
    if solve_pin is not None:
        if setup.free_flight:
            from .fitted_conditions import free_solve
            progress("Solving the inertia-relieved airframe")
            u = free_solve(matrix, f, x, t, bodies, cards)
        else:
            progress("Solving the restrained airframe")
            u = solve(matrix, f, fixed)
    else:
        saved = json.loads(_bytes(result/"report.json", 32*1024**2))
        if saved["preview_sha256"] != preview["sha256"]:
            raise ValueError("The reviewed result belongs to a different preview.")
        u = _array(result, "displacement.npy", saved["displacement"], np.float64, 3, len(x))
    if setup.free_flight:
        from .fitted_conditions import verify_reference
        verify_reference(x, t, bodies, cards, u)
    progress("Checking equilibrium and recovering part stresses")
    report, stress = check(x, t, bodies, cards, setup, links, k, groups, fixed, matrix, f, u)
    if solve_pin is not None:
        if _read(root, solve_pin)[0]["sha256"] != solve_pin:
            raise ValueError("The load preview changed while solving.")
        with TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp)/"verified"
            stage.mkdir()
            pin = _write_array(stage, "displacement.npy", u)
            field = _write_array(stage, "von-mises.npy", stress[:, None])
            _save(stage/"report.json", dict(preview_sha256=solve_pin, displacement=pin, stress=field, result=report))
            publish_new(lambda: stage.rename(result), result)
    else:
        recorded = _array(result, "von-mises.npy", saved["stress"], np.float64, 1, len(t))
        if (recorded.shape != (len(t), 1) or not np.allclose(recorded[:, 0], stress, atol=1.e-5, rtol=1.e-8)
                or not _same(saved["result"], report, absolute=1.e-7)):
            raise ValueError("Retained assembly results failed deterministic replay.")
    if include_operators:
        view["operators"] = cards, links, k
    return dict(view, u=u, stress=stress, report=report)
