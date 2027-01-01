"""Explicit, single-body HELIX print studies. The voids are already in STEP."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import numpy as np

from .models import Material
from .solids import SolidCase, SolidGeometry, SolidMesh, solid_preset


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _check_mass(data, mass, cg=None, inertia=None):
    c = np.asarray(data["cg_m"], dtype=float)
    t = np.asarray(data["inertia_kg_m2"], dtype=float)
    if (not _positive(data["mass_kg"]) or not math.isclose(data["mass_kg"], mass, rel_tol=1e-8)
            or c.shape != (3,) or t.shape != (3, 3) or not np.all(np.isfinite(c))
            or not np.all(np.isfinite(t)) or not np.allclose(t, t.T, atol=1e-18)
            or np.linalg.eigvalsh(t).min() <= 0):
        raise ValueError("Printed mass, CG or inertia is invalid.")
    if cg is not None and (not np.allclose(c, cg, atol=1e-12, rtol=1e-8)
                           or not np.allclose(t, inertia, atol=1e-18, rtol=1e-8)):
        raise ValueError("Print selection moments disagree with the parts.")
    return c, t


def read_printed(path):
    path = Path(path)
    if path.is_dir():
        path = path/"printed.json"
    if path.is_symlink() or path.stat().st_size > 8 << 20:
        raise ValueError("Choose a regular HELIX print manifest under 8 MiB.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("format") != "helix-printed-cad"
            or data.get("version") != 1 or data.get("units") != "mm" or data.get("frame") != "aircraft"
            or not isinstance(data.get("parts"), list) or not 1 <= len(data["parts"]) <= 1024):
        raise ValueError("Expected a HELIX v1 print kit in aircraft millimetres.")
    seen, rows, total = set(), {}, 0
    first = np.zeros(3)
    for row in data["parts"]:
        name, filename = row["name"], row["file"]
        if (not isinstance(name, str) or not name.strip() or len(name) > 200 or name.casefold() in seen
                or not re.fullmatch(r"HELIX-[A-Za-z0-9_-]{1,128}\.step", filename)
                or filename.casefold() in seen):
            raise ValueError("Unsafe or repeated printed part identity.")
        seen.update((name.casefold(), filename.casefold()))
        step = path.parent/filename
        if not step.is_file() or step.is_symlink():
            raise ValueError("Missing or linked printed STEP.")
        total += step.stat().st_size
        if total > 256 << 20:
            raise ValueError("Printed STEP budget exceeded.")
        raw = step.read_bytes()
        record = {k: v for k, v in row.items() if k != "sha256"}
        payload = json.dumps(record, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        tag = b"/* HELIX_PRINT_V1 "+sha256(payload).hexdigest().encode()+b" */"
        if sha256(raw).hexdigest() != row["sha256"] or tag not in raw[:120]:
            raise ValueError(f"Printed STEP or assignment changed for {name}. Re-export from HELIX.")
        p = row["profile"]
        if (row["mode"] not in ("Parametric CAD", "Slicer-derived CAD")
                or not all(_positive(p[k]) for k in ("density", "line", "layer", "outer", "inner"))
                or not _positive(row["volume_mm3"]) or not _positive(row["solid_mm3"])
                or row["volume_mm3"] > row["solid_mm3"]*1.00001):
            raise ValueError("Invalid printed geometry, density or profile.")
        m = row["volume_mm3"]*1.e-9*p["density"]
        center, _ = _check_mass(row, m)
        first += m*center
        rows[name] = row
    mass = math.fsum(r["mass_kg"] for r in rows.values())
    cg = first/mass
    tensor = np.zeros((3, 3))
    for row in rows.values():
        delta = np.asarray(row["cg_m"])-cg
        tensor += row["inertia_kg_m2"]+row["mass_kg"]*((delta@delta)*np.eye(3)-np.outer(delta, delta))
    _check_mass(data["selected"], mass, cg, tensor)
    return rows


def mesh_request(row, size_mm=None):
    p = row["profile"]
    if size_mm is None:
        size_mm = min(p["outer"], p["inner"], p["line"])
    if not _positive(size_mm):
        raise ValueError("Enter a positive mesh size in mm.")
    return SolidGeometry(shape="step", step_units="mm", mesh_size_m=size_mm/1000,
                         cad_mesh_profile="thin_features")


def mesh_properties(mesh, density):
    """Integrate C3D10 mass moments with the mesher's four-point rule."""
    from .solids import GAUSS, shape
    nodes = np.asarray(mesh.nodes)
    origin = nodes.mean(axis=0)
    xyz = (nodes-origin)[np.asarray(mesh.tetrahedra)]
    volume = 0.
    first = np.zeros(3)
    second = np.zeros((3, 3))
    for point in GAUSS:
        n, d = shape(point)
        w = np.linalg.det(np.einsum("eni,nj->eij", xyz, d))/24
        if not np.isfinite(w).all() or np.any(w <= 0):
            raise ValueError("Invalid printed mesh Jacobian.")
        position = np.einsum("eni,n->ei", xyz, n)
        volume += w.sum()
        first += w @ position
        second += (position.T*w) @ position
    central = second-np.outer(first, first)/volume
    return dict(volume_m3=float(volume), mass_kg=float(volume*density),
                cg_m=(origin+first/volume).tolist(),
                inertia_kg_m2=(density*(np.trace(central)*np.eye(3)-central)).tolist())


def verify_mesh(mesh, row, *, details=None):
    info = mesh.provenance
    volume = row["volume_mm3"]*1.e-9
    if (info.get("cad_sha256") != row["sha256"]
            or info.get("geometry", {}).get("step_units") != "mm"
            or not _positive(info.get("mesh_volume_m3")) or not _positive(info.get("cad_volume_m3"))
            or not math.isclose(info["cad_volume_m3"], volume, rel_tol=1.e-4)
            or abs(info["mesh_volume_m3"]/volume-1) > .02):
        raise ValueError("Print identity or volume changed during meshing. Inspect units and refine.")
    actual = mesh_properties(mesh, row["profile"]["density"])
    if not math.isclose(actual["volume_m3"], info["mesh_volume_m3"], rel_tol=1e-8):
        raise ValueError("Mesh coordinates disagree with the recorded volume.")
    delta = np.asarray(actual["cg_m"])-np.asarray(row["cg_m"])
    span = np.linalg.norm(np.ptp(np.asarray(mesh.nodes), axis=0))
    if not np.isfinite(delta).all() or np.linalg.norm(delta) > .02*span:
        raise ValueError("Printed mesh CG differs from CAD by over 2% of the bounding diagonal.")
    if details is not None:
        details.update(actual, cg_delta_mm=(delta*1000).tolist(),
                       mass_error_pct=100*(actual["volume_m3"]/volume-1))
    # CAD band detection sees periodic seams, but the straight interior webs
    # of printed solids also amplify displacement rounding. Use the installed
    # HELIX check on the validated study mesh. Keep the raw mesh archive intact.
    info["displacement_verification"] = "calculix-dat-rounding-intervals"
    return actual["mass_kg"]


def study(args):
    from .solid_meshing import mesh_solid
    manifest = args.manifest
    rows = read_printed(manifest)
    name = args.part or (next(iter(rows)) if len(rows) == 1 else None)
    if name not in rows:
        raise ValueError("Choose --part from "+", ".join(rows))
    row = rows[name]
    root = manifest if manifest.is_dir() else manifest.parent
    params = (args.young_gpa, args.poisson, args.cantilever_n)
    solve = any(v is not None for v in params)
    card = None
    if getattr(args, "print_card", None):
        from .print_strength import read_card
        card = read_card(args.print_card)
        if (card.step_sha256 != row["sha256"] or not args.cantilever_n
                or params[:2] != (None, None)):
            raise ValueError("Use a matching print card and nonzero force without isotropic inputs.")
    if solve and card is None and (None in params or not args.cantilever_n):
        raise ValueError("A screening solve needs --young-gpa, --poisson and nonzero --cantilever-n.")
    if solve and card is None:
        material = Material(young_modulus_pa=args.young_gpa*1.e9, poisson_ratio=args.poisson)
    folder = mesh_solid(mesh_request(row, args.size_mm), args.output, cad_file=root/row["file"],
                        expected_cad_sha256=row["sha256"], timeout_s=args.timeout)
    mesh = SolidMesh.model_validate_json((folder/"mesh.json").read_text(encoding="utf-8"))
    from .print_measurements import observations
    integrated = {}
    mass = verify_mesh(mesh, row, details=integrated)
    result = dict(part=name, mesh=str(folder/"mesh.json"), elements=len(mesh.tetrahedra),
                  sha256=row["sha256"], cad_mass_kg=row["mass_kg"], mesh_mass_kg=mass,
                  mesh_properties=integrated, scale_observations=observations(root, row),
                  cg_m=row["cg_m"], inertia_kg_m2=row["inertia_kg_m2"],
                  assumption="Bonded isotropic solid screening only. No printed-strength qualification.")
    if solve:
        from .calculix import solve_solid
        if not {"xmin", "xmax"} <= mesh.face_regions.keys():
            raise ValueError("No planar X end faces. Select actual supports and loads in the 3D workbench.")
        base = solid_preset(mesh, force_n=args.cantilever_n)
        if card is not None:
            from .print_strength import PrintRequest, solve as directional, summary
            request = PrintRequest(base=base, part=row, card=card)
            result.update(summary(directional(request, args.output, executable=args.executable,
                                               timeout_s=args.timeout)))
            result["assumption"] = result["print_strength"]["scope"]
        else:
            case = SolidCase.model_validate(dict(base.model_dump(), name="Printed "+name[:180], material=material))
            result["solve"] = str(solve_solid(case, args.output, executable=args.executable, timeout_s=args.timeout))
    return result
