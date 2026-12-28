"""Bounded mesh-only interchange. Material models and solver decks are not imported."""

import json, re
from pathlib import Path
from importlib.metadata import version
import numpy as np
from .solids import SolidMesh, FACES, EDGES
from .models import CaseError

UNITS = {"m": 1.0, "mm": 0.001, "cm": 0.01, "in": 0.0254}


def _sections(text):
    section, lines = None, []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            if section is not None:
                yield section, lines
            section, lines = [v.strip() for v in line[1:].split(",")], []
        else:
            if section is None:
                raise CaseError("INP data precedes a keyword.")
            lines.append(line)
    if section is not None:
        yield section, lines


def _params(section):
    return {
        x.split("=", 1)[0]
        .strip()
        .upper(): x.split("=", 1)[1].strip().strip('"') if "=" in x else True
        for x in section[1:]
    }


def _name(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 64
        or any(ord(c) < 32 for c in value)
    ):
        raise CaseError("Mesh set names must contain 1..64 printable characters.")
    return value.upper()


def read_inp(path):
    """Explicit C3D4/C3D10 subset, arbitrary IDs, continued elements and named sets."""
    nodes, elements, ndefs, edefs, surfaces, ignored = {}, {}, {}, {}, {}, set()
    types = set()
    parts = instances = 0
    for section, lines in _sections(path.read_text(encoding="utf-8-sig")):
        key = section[0].upper()
        params = _params(section)
        if key in {
            "INCLUDE",
            "SYSTEM",
            "TRANSFORM",
            "NGEN",
            "NFILL",
            "NCOPY",
            "ELGEN",
            "ELCOPY",
        }:
            raise CaseError(
                f"Unsupported INP geometry directive: *{key}. Export an explicit mesh."
            )
        if key == "PART":
            parts += 1
            if parts > 1:
                raise CaseError("Only one INP part is supported.")
        elif key == "INSTANCE":
            instances += 1
            if instances > 1 or lines:
                raise CaseError(
                    "Multiple or transformed INP instances require an explicit single-body mesh export."
                )
        elif key == "NODE":
            if params.get("SYSTEM", "R").upper() != "R":
                raise CaseError("Only rectangular INP node coordinates are supported.")
            ids = []
            for line in lines:
                fields = [x.strip() for x in line.split(",") if x.strip()]
                if len(fields) != 4:
                    raise CaseError("INP nodes require ID, X, Y, Z.")
                i = int(fields[0])
                xyz = [float(x.replace("D", "E").replace("d", "e")) for x in fields[1:]]
                if i <= 0 or i in nodes:
                    raise CaseError("Duplicate or invalid INP node ID.")
                nodes[i] = xyz
                ids.append(i)
            if "NSET" in params:
                ndefs.setdefault(_name(params["NSET"]), []).extend(ids)
        elif key == "ELEMENT":
            kind = str(params.get("TYPE", "")).upper()
            if kind not in {"C3D4", "C3D10"}:
                raise CaseError(
                    f"Unsupported element {kind}; export C3D4 or C3D10 tetrahedra."
                )
            types.add(kind)
            width = 5 if kind == "C3D4" else 11
            values = [
                int(x.strip()) for line in lines for x in line.split(",") if x.strip()
            ]
            if len(values) % width:
                raise CaseError("Incomplete INP element connectivity.")
            ids = []
            for k in range(0, len(values), width):
                i, *conn = values[k : k + width]
                if i <= 0 or i in elements:
                    raise CaseError("Duplicate or invalid INP element ID.")
                elements[i] = conn
                ids.append(i)
            if "ELSET" in params:
                edefs.setdefault(_name(params["ELSET"]), []).extend(ids)
        elif key in {"NSET", "ELSET"}:
            target = ndefs if key == "NSET" else edefs
            name = _name(params.get(key))
            values = []
            if "GENERATE" in params:
                for line in lines:
                    nums = [int(x) for x in line.split(",") if x.strip()]
                    if len(nums) not in {2, 3}:
                        raise CaseError("Invalid generated mesh set.")
                    start, end = nums[:2]
                    stride = nums[2] if len(nums) == 3 else 1
                    if (
                        start < 1
                        or end < start
                        or stride < 1
                        or (end - start) // stride > 30000
                    ):
                        raise CaseError("Generated mesh set exceeds the import budget.")
                    values.extend(range(start, end + 1, stride))
            else:
                for line in lines:
                    values.extend(
                        int(x) if x.strip().isdigit() else _name(x.strip())
                        for x in line.split(",")
                        if x.strip()
                    )
            target.setdefault(name, []).extend(values)
        elif key == "SURFACE":
            if str(params.get("TYPE", "ELEMENT")).upper() != "ELEMENT":
                raise CaseError("Only element-face INP surfaces are supported.")
            target = surfaces.setdefault(_name(params.get("NAME")), [])
            for line in lines:
                values = [x.strip() for x in line.split(",") if x.strip()]
                if len(values) != 2 or values[1].upper() not in {
                    "S1",
                    "S2",
                    "S3",
                    "S4",
                }:
                    raise CaseError("INP surfaces require an element/set and S1..S4.")
                ref = int(values[0]) if values[0].isdigit() else _name(values[0])
                target.append((ref, int(values[1][1])))
        elif key not in {
            "HEADING",
            "PREPRINT",
            "END PART",
            "ASSEMBLY",
            "END ASSEMBLY",
            "END INSTANCE",
        }:
            ignored.add(key)
    if len(types) != 1 or not nodes or not elements:
        raise CaseError("Import one homogeneous C3D4 or C3D10 volume mesh.")

    def expand(defs, valid):
        result = {}
        active = set()

        def visit(name):
            if name in result:
                return result[name]
            if name not in defs or name in active:
                raise CaseError("Unknown or cyclic mesh set reference.")
            active.add(name)
            values = set()
            for item in defs[name]:
                values.update([item] if isinstance(item, int) else visit(item))
                if len(values) > len(valid):
                    raise CaseError("Mesh set exceeds the imported entity count.")
            active.remove(name)
            if not values <= valid:
                raise CaseError("Mesh set contains an unknown node/element ID.")
            result[name] = sorted(values)
            return result[name]

        for name in defs:
            visit(name)
        return result

    nsets, esets = expand(ndefs, set(nodes)), expand(edefs, set(elements))
    gids, eids = sorted(nodes), sorted(elements)
    lookup = {i: j for j, i in enumerate(gids)}
    elook = {i: j for j, i in enumerate(eids)}
    try:
        cells = [[lookup[i] for i in elements[e]] for e in eids]
        faces = {
            name: [
                (elook[e], face)
                for ref, face in pairs
                for e in ([ref] if isinstance(ref, int) else esets[ref])
            ]
            for name, pairs in surfaces.items()
        }
    except KeyError as exc:
        raise CaseError(
            "Connectivity or surface references an unknown mesh ID."
        ) from exc
    return (
        [nodes[i] for i in gids],
        cells,
        {k: [lookup[i] for i in v] for k, v in nsets.items()},
        {k: [elook[i] for i in v] for k, v in esets.items()},
        faces,
        {
            "original_node_ids": gids,
            "original_element_ids": eids,
            "ignored_keywords": sorted(ignored),
        },
    )


def read_meshio(path):
    if path.suffix.lower() == ".vtu":
        # VTK's native reader handles raw-appended/compressed VTU emitted by
        # modern tools. The legacy meshio version required by SolidsPy does not.
        if version("pyvista") != "0.49.1" or version("vtk") != "9.7.1":
            raise CaseError(
                "VTU interchange requires the qualified PyVista/VTK packages."
            )
        import pyvista as pv

        data = pv.read(path)
        if not isinstance(data, pv.UnstructuredGrid):
            raise CaseError("VTU must contain an unstructured tetrahedral mesh.")
        cells = data.cells_dict
        allowed = {1, 3, 5, 10, 21, 22, 24}
        if any(int(k) not in allowed for k in cells):
            raise CaseError("VTU contains unsupported non-tetrahedral cells.")
        kinds = [k for k in [10, 24] if k in cells and len(cells[k])]
        if len(kinds) != 1:
            raise CaseError("Import one homogeneous tetrahedral volume mesh.")
        return (
            data.points,
            cells[kinds[0]],
            {},
            {},
            {},
            {
                "reader": "PyVista/VTK",
                "pyvista_version": version("pyvista"),
                "vtk_version": version("vtk"),
            },
        )
    if version("meshio") != "3.0.0":
        raise CaseError(
            "The qualified interchange reader requires meshio==3.0 (compatible with SolidsPy)."
        )
    import meshio

    data = meshio.read(str(path))
    allowed = {"tetra", "tetra10", "triangle", "triangle6", "line", "line3", "vertex"}
    if any(k not in allowed for k in data.cells):
        raise CaseError(
            "Only tetrahedral volumes and their boundary entities can be imported."
        )
    kinds = [k for k in ["tetra", "tetra10"] if k in data.cells and len(data.cells[k])]
    if len(kinds) != 1:
        raise CaseError("Import one homogeneous tetrahedral volume mesh.")
    cells = np.asarray(data.cells[kinds[0]])
    node_sets = {str(k): np.asarray(v).tolist() for k, v in data.node_sets.items()}
    # meshio normalizes Gmsh tetra10 ordering to VTK/CalculiX ordering.
    surface_tags = []
    for kind in ["triangle", "triangle6"]:
        if kind not in data.cells:
            continue
        tags = data.cell_data.get(kind, {}).get("gmsh:physical")
        if tags is not None:
            for name, pair in data.field_data.items():
                if len(pair) == 2 and int(pair[1]) == 2:
                    surface_tags.extend(
                        (str(name), list(row))
                        for row, tag in zip(data.cells[kind], tags)
                        if int(tag) == int(pair[0])
                    )
    return (
        data.points,
        cells,
        node_sets,
        {},
        {},
        {"meshio_version": version("meshio"), "surface_tags": surface_tags},
    )


def normalize_mesh(
    points, cells, node_sets, element_sets, face_sets, provenance, units
):
    if units not in UNITS:
        raise CaseError("Select m, mm, cm or in as source units.")
    x = np.asarray(points, dtype=float)
    t = np.asarray(cells, dtype=int)
    if x.ndim != 2 or x.shape[1] != 3 or len(x) > 30000 or not np.isfinite(x).all():
        raise CaseError("Expected finite XYZ nodes within the 30,000-node budget.")
    if (
        t.ndim != 2
        or t.shape[1] not in {4, 10}
        or len(t) > 12000
        or not len(t)
        or t.min() < 0
        or t.max() >= len(x)
    ):
        raise CaseError("Invalid or oversized tetrahedral connectivity.")
    x = (x * UNITS[units]).tolist()
    linear = t.shape[1] == 4
    # Promotion changes interpolation order, not source geometry. Shared edge
    # midpoints are created once so adjacent quadratic elements remain conforming.
    if linear:
        mids = {}
        upgraded = []
        for row in t:
            edges = []
            for a, b in EDGES:
                key = tuple(sorted((int(row[a]), int(row[b]))))
                if key not in mids:
                    mids[key] = len(x)
                    x.append(((np.asarray(x[key[0]]) + x[key[1]]) / 2).tolist())
                edges.append(mids[key])
            upgraded.append([*row.tolist(), *edges])
        t = np.asarray(upgraded, dtype=int)
    if len(x) > 30000:
        raise CaseError(
            "Quadratic promotion exceeds 30,000 nodes; export a coarser mesh."
        )
    # Resolve source sets before final SolidMesh validates connectivity/Jacobians.
    node_sets = {k: sorted(set(int(i) for i in v)) for k, v in node_sets.items()}
    if len(node_sets) > 512 or len(element_sets) > 512 or len(face_sets) > 512:
        raise CaseError("Import at most 512 sets of each type.")
    if any(
        not k or not v or min(v) < 0 or max(v) >= len(points)
        for k, v in node_sets.items()
    ):
        raise CaseError("Invalid imported node set.")
    counts = {}
    for e, row in enumerate(t):
        for f, local in enumerate(FACES, 1):
            counts.setdefault(tuple(sorted(row[list(local[:3])])), []).append((e, f))
    boundary = {k: v[0] for k, v in counts.items() if len(v) == 1}
    groups = {k: sorted(set(tuple(v) for v in vals)) for k, vals in face_sets.items()}
    for name, ids in provenance.pop("surface_tags", []):
        key = tuple(sorted(ids[:3]))
        if key not in boundary:
            raise CaseError("Named Gmsh surface is not on the exterior boundary.")
        e, face = boundary[key]
        if len(ids) == 6 and set(ids) != set(t[e, list(FACES[face - 1])]):
            raise CaseError("Quadratic surface nodes do not match the volume boundary.")
        groups.setdefault(name, []).append(boundary[key])
    groups.setdefault("boundary", list(boundary.values()))
    coords = np.asarray(x)
    for axis, label in enumerate("xyz"):
        span = np.ptp(coords[:, axis])
        tol = max(np.ptp(coords, axis=0)) * 1e-7
        for side, value in [
            ("min", coords[:, axis].min()),
            ("max", coords[:, axis].max()),
        ]:
            pairs = [
                pair
                for pair in boundary.values()
                if np.max(
                    np.abs(coords[t[pair[0], list(FACES[pair[1] - 1])], axis] - value)
                )
                <= tol
            ]
            if pairs:
                groups.setdefault(label + side, pairs)
    provenance.update(
        source_units=units,
        linear_promoted_to_quadratic=linear,
        imported_node_sets=node_sets,
        imported_element_sets=element_sets,
        warnings=[
            "Mesh-only import: assign and verify ANVIL material, supports and loads before solving."
        ],
    )
    if linear:
        provenance["warnings"].append(
            "C3D4 promoted to straight-sided C3D10; original node sets do not automatically include new mid-edge nodes. Use face sets to constrain a complete face."
        )
    return SolidMesh(
        nodes=x, tetrahedra=t.tolist(), face_regions=groups, provenance=provenance
    )


def import_volume(path, units):
    source = Path(path)
    values = (
        read_inp(source) if source.suffix.lower() == ".inp" else read_meshio(source)
    )
    return normalize_mesh(*values, units)
