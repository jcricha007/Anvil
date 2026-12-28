"""Original, headless MYSTRAN membrane deck exporter; no native solver is run.

The writer targets the upstream large-field reader and SOL 1 example cited in
docs/ANVIL_006.md. Deck fidelity is checked here; native element equivalence and
native results are deliberately not certified by this input-only bridge.
"""

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from uuid import uuid4

import numpy as np

from .io import case_digest, write_case, write_json_record
from .models import AnalysisCase, CaseError

UPSTREAM_COMMIT = "3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f"
NUMERIC_TOLERANCE = 1e-9
GEOMETRY_TOLERANCE = 1e-8
WARNINGS = [
    "Export only: MYSTRAN has not been executed or certified by ANVIL.",
    "CTRIA3 with membrane-only PSHELL maps the in-plane model; native element equivalence is not certified.",
    "All grids restrain uz, rx, ry and rz. This deck does not model plate bending or 3D behavior.",
]


def _real(value: float) -> str:
    """A finite, explicit real in 16 columns, with bounded conversion error."""
    value = float(value)
    if math.isfinite(value):
        for precision in range(17, 0, -1):
            candidate = format(value, f".{precision}g").upper()
            if "." not in candidate and "E" not in candidate:
                candidate += "."
            if len(candidate) <= 16:
                parsed = float(candidate)
                if math.isfinite(parsed) and (parsed == value or
                        (value != 0 and parsed != 0 and abs(parsed/value - 1) <= NUMERIC_TOLERANCE)):
                    return candidate
    raise CaseError(f"MYSTRAN cannot represent {value!r} within the 16-column precision limit.")


def _compile(case: AnalysisCase) -> tuple[str, dict]:
    # Revalidate mutable lists and model_construct inputs at the public boundary.
    case = AnalysisCase.model_validate(case.model_dump())
    converted = []

    def real(value):
        token = _real(value)
        converted.append((float(value), float(token)))
        return token

    lines = ["$ ANVIL MYSTRAN input bridge: EXPORT ONLY; not a verified solve",
             "$ SI: m, N, Pa. XY membrane only; no bending or 3D capability.",
             "$ case_sha256=" + case_digest(case),
             "SOL 1", "CEND", "TITLE = ANVIL membrane export", "ECHO = NONE",
             "DISP(PRINT,PUNCH) = ALL", "SPCFORCE(PRINT,PUNCH) = ALL",
             "STRESS(PRINT,PUNCH,VONMISES) = ALL",
             "STRAIN(PRINT,FIBER,VONMISES) = ALL", "SPC = 1", "SUBCASE 1"]
    # Consolidate duplicates with fsum BEFORE formatting. Keep support loads.
    loads = defaultdict(lambda: [[], []])
    for load in case.loads:
        loads[load.node][0].append(load.fx_n)
        loads[load.node][1].append(load.fy_n)
    try:
        forces = {node: (math.fsum(fx), math.fsum(fy)) for node, (fx, fy) in loads.items()}
    except (OverflowError, ValueError) as exc:
        raise CaseError("MYSTRAN nodal load accumulation overflowed.") from exc
    if any(fx or fy for fx, fy in forces.values()):
        lines.append("  LOAD = 2")
    lines.append("BEGIN BULK")
    serial = 0

    def card(name, *fields):
        nonlocal serial
        if len(fields) > 8 or any(len(str(f)) > 16 for f in fields):
            raise CaseError("MYSTRAN large-field card exceeds supported field count or width.")
        serial += 1
        label = f"*{serial:07d}"
        values = [str(f).rjust(16) for f in fields] + [" "*16]*(8 - len(fields))
        # Exactly two physical 80-column lines per logical card. The explicit
        # matching label is required by upstream FFIELD2; final label is blank.
        lines.append(f"{name + '*':<8}" + "".join(values[:4]) + label)
        lines.append(label + "".join(values[4:]) + " "*8)

    rounded_nodes = []
    for node, (x, y) in enumerate(case.nodes, 1):
        sx, sy = real(x), real(y)
        rounded_nodes.append((float(sx), float(sy)))
        card("GRID", node, 0, sx, sy, "0.", 0)
    for element, tri in enumerate(case.triangles, 1):
        card("CTRIA3", element, 1, *(n+1 for n in tri))
    young, nu, thickness = (real(case.material.young_modulus_pa),
                            real(case.material.poisson_ratio), real(case.thickness_m))
    # Only MID1 is populated; blank MID2 and MID3 disable bending/shear.
    card("PSHELL", 1, 1, thickness)
    card("MAT1", 1, young, "", nu)
    fixed = defaultdict(set)
    for constraint in case.constraints:
        if constraint.ux:
            fixed[constraint.node].add("1")
        if constraint.uy:
            fixed[constraint.node].add("2")
    for node in range(len(case.nodes)):
        components = "".join(sorted(fixed[node] | set("3456")))
        card("SPC", 1, node+1, components, "0.")
    force_count = 0
    for node, force in sorted(forces.items()):
        for component, value in enumerate(force):
            if value:
                direction = ("1.", "0.") if component == 0 else ("0.", "1.")
                card("FORCE", 2, node+1, 0, real(value), *direction, "0.")
                force_count += 1
    lines.append("ENDDATA")

    # Conversion can be accurate relative to an absolute coordinate yet destroy
    # small elements far from the origin. Check each edge and triangle area.
    original, rounded = np.asarray(case.nodes), np.asarray(rounded_nodes)
    worst_geometry_error = 0.0
    for tri in case.triangles:
        a = original[list(tri)]
        b = rounded[list(tri)]
        edges_a = a[[1, 2, 0]] - a
        edges_b = b[[1, 2, 0]] - b
        lengths = np.linalg.norm(edges_a, axis=1)
        edge_error = float(np.max(np.linalg.norm(edges_b - edges_a, axis=1)/lengths))
        area_a = np.linalg.det((a[1:] - a[0]).T)
        area_b = np.linalg.det((b[1:] - b[0]).T)
        area_error = float(abs(area_b/area_a - 1))
        if not math.isfinite(edge_error) or not math.isfinite(area_error):
            raise CaseError("MYSTRAN geometry precision audit produced a non-finite value.")
        worst_geometry_error = max(worst_geometry_error, edge_error, area_error)
        if not math.isfinite(worst_geometry_error) or worst_geometry_error > GEOMETRY_TOLERANCE:
            raise CaseError("MYSTRAN coordinate formatting changes element geometry beyond 1e-8; "
                            "translate the mesh closer to the origin before exporting.")
    # Recheck material bounds and support rank after decimal conversion.
    rounded_case = case.model_dump()
    rounded_case.update(nodes=rounded_nodes, thickness_m=float(thickness))
    rounded_case["material"].update(young_modulus_pa=float(young), poisson_ratio=float(nu))
    try:
        AnalysisCase.model_validate(rounded_case)
    except ValueError as exc:
        raise CaseError(f"MYSTRAN formatted case is invalid: {exc}") from exc
    shear_modulus = float(young)/(2*(1+float(nu)))
    if not math.isfinite(shear_modulus) or shear_modulus <= 0:
        raise CaseError("MYSTRAN implied shear modulus must be finite and positive.")
    audit = {"max_numeric_relative_error": max((abs(b/a - 1) if a else 0 for a, b in converted), default=0),
             "max_element_geometry_relative_error": worst_geometry_error,
             "numeric_relative_tolerance": NUMERIC_TOLERANCE,
             "geometry_relative_tolerance": GEOMETRY_TOLERANCE,
             "force_cards": force_count}
    return "\n".join(lines) + "\n", audit


def render_mystran_deck(case: AnalysisCase) -> str:
    """Return a deterministic ASCII SOL 1 membrane deck; never executes MYSTRAN."""
    return _compile(case)[0]


def export_mystran(case: AnalysisCase, root: str | Path, *, mesh_project=None) -> Path:
    """Create a unique, traceable export folder after validating all inputs."""
    from . import __version__
    case = AnalysisCase.model_validate(case.model_dump())
    if mesh_project is not None:
        from .regions import MeshProject, build_region_case
        mesh_project = MeshProject.model_validate(mesh_project.model_dump())
        if case_digest(build_region_case(mesh_project)) != case_digest(case):
            raise CaseError("Mesh project assignments do not match the case being exported.")
    deck, audit = _compile(case)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = Path(root)/f"mystran-{stamp}-{uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    write_case(case, folder/"case.json")
    # write_bytes gives identical LF-only ASCII decks on Windows and POSIX.
    (folder/"model.bdf").write_bytes(deck.encode("ascii"))
    mapping = {"schema_version": "1.0", "case_sha256": case_digest(case),
               "nodes": [{"anvil_node": i, "mystran_grid": i+1} for i in range(len(case.nodes))],
               "elements": [{"anvil_element": i, "mystran_element": i+1} for i in range(len(case.triangles))],
               "property_id": 1, "material_id": 1, "spc_set_id": 1,
               "load_set_id": 2 if audit["force_cards"] else None}
    (folder/"id-map.json").write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
    if mesh_project is not None:
        write_json_record(mesh_project, folder/"mesh-project.json")
    warnings = list(WARNINGS)
    if not audit["force_cards"]:
        warnings.append("Zero resultant nodal loads: LOAD selection is omitted; native zero-load acceptance is unverified.")
    manifest = {"schema_version": "1.0", "kind": "mystran_input_export", "status": "export_only",
                "created_utc": stamp, "application_version": __version__, "case_sha256": case_digest(case),
                "target_upstream_commit": UPSTREAM_COMMIT, "native_solver_executed": False,
                "units": "SI", "analysis": case.analysis, "warnings": warnings, "format_audit": audit,
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}}
    (folder/"manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return folder
