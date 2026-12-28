"""Bounded, original reader for the documented Gmsh MSH 2.2 ASCII subset."""

import hashlib
from pathlib import Path
import shlex

import numpy as np

from .mesh import MeshDefinition, MeshSource
from .models import CaseError

UNIT_SCALE = {"m": 1.0, "mm": 0.001, "cm": 0.01, "in": 0.0254}
MAX_FILE_BYTES = 32*1024*1024


def import_gmsh(path: str | Path, *, units: str) -> MeshDefinition:
    if units not in UNIT_SCALE:
        raise CaseError("Choose source coordinate units explicitly: m, mm, cm, or in.")
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise CaseError("Mesh input exceeds the 32 MiB import limit.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise CaseError("Mesh input exceeds the 32 MiB import limit.")
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise CaseError("Expected UTF-8 Gmsh 2.2 ASCII mesh; binary meshes are unsupported.") from exc
    try:
        sections, i = {}, 0
        while i < len(lines):
            section = lines[i].strip()
            i += 1
            if not section:
                continue
            if section not in {"$MeshFormat", "$PhysicalNames", "$Nodes", "$Elements"}:
                raise CaseError(f"Unsupported section {section!r}; export a geometry-only MSH 2.2 ASCII mesh.")
            if section in sections:
                raise CaseError(f"Duplicate mesh section {section}.")
            body = []
            while i < len(lines) and lines[i].strip() != "$End" + section[1:]:
                body.append(lines[i].strip())
                i += 1
            if i == len(lines):
                raise CaseError(f"Missing end marker for {section}.")
            sections[section] = body
            i += 1
        header = sections.get("$MeshFormat", [])
        if len(header) != 1 or header[0].split() != ["2.2", "0", "8"]:
            raise CaseError("Only Gmsh MSH 2.2 ASCII is supported. Export with Mesh.MshFileVersion=2.2 and Mesh.Binary=0.")

        def records(section, limit):
            body = sections.get(section)
            if not body:
                raise CaseError(f"Missing or empty {section} section.")
            count = int(body[0])
            if count < 0 or count > limit or len(body) != count + 1:
                raise CaseError(f"Invalid count in {section} (limit {limit}).")
            return body[1:]

        names = {}
        if "$PhysicalNames" in sections:
            for line in records("$PhysicalNames", 10000):
                tokens = shlex.split(line)
                if len(tokens) != 3:
                    raise CaseError("PhysicalNames entries require dimension, tag and a quoted name.")
                dim, tag = int(tokens[0]), int(tokens[1])
                if dim not in (0, 1, 2) or tag <= 0 or (dim, tag) in names:
                    raise CaseError("Physical groups must have unique positive tags in dimensions 0, 1, or 2.")
                if tokens[2] in [v for (d, _), v in names.items() if d == dim]:
                    raise CaseError("Physical group names must be unique within each dimension.")
                names[dim, tag] = tokens[2]
        points, node_ids, mapping = [], [], {}
        for line in records("$Nodes", 20000):
            tokens = line.split()
            if len(tokens) != 4:
                raise CaseError("Each Gmsh node must contain a tag and three coordinates.")
            tag = int(tokens[0])
            if tag <= 0 or tag in mapping:
                raise CaseError("Node tags must be unique positive integers.")
            mapping[tag] = len(points)
            node_ids.append(tag)
            points.append([float(v)*UNIT_SCALE[units] for v in tokens[1:]])
        xyz = np.asarray(points)
        if len(points) < 3 or not np.isfinite(xyz).all():
            raise CaseError("Mesh requires at least three finite nodes.")
        span = max(float(np.ptp(xyz[:, :2], axis=0).max()), np.finfo(float).tiny)
        z0 = float(xyz[0, 2])
        if np.max(abs(xyz[:, 2] - z0)) > max(span*1e-10, abs(z0)*1e-14):
            raise CaseError("Mesh must lie in a constant-z plane parallel to XY; warped/tilted 3D meshes are unsupported.")
        triangles, triangle_ids, node_regions, edge_regions, element_regions = [], [], {}, {}, {}
        element_ids, reoriented = set(), 0
        groups_seen = {}
        for line in records("$Elements", 120000):
            tokens = [int(t) for t in line.split()]
            if len(tokens) < 3:
                raise CaseError("Malformed Gmsh element.")
            tag, kind, ntags = tokens[:3]
            if tag <= 0 or tag in element_ids or ntags < 0:
                raise CaseError("Element tags must be unique positive integers and tag counts nonnegative.")
            element_ids.add(tag)
            if kind not in (15, 1, 2):
                raise CaseError(f"Element type {kind} is unsupported; use linear triangles with optional lines/points. No quads, higher-order or 3D cells.")
            count = {15: 1, 1: 2, 2: 3}[kind]
            if len(tokens) != 3 + ntags + count:
                raise CaseError(f"Incorrect connectivity/tag count for element {tag}.")
            try:
                indices = [mapping[n] for n in tokens[3+ntags:]]
            except KeyError as exc:
                raise CaseError(f"Element {tag} references an unknown node tag.") from exc
            physical = tokens[3] if ntags else 0
            if physical < 0:
                raise CaseError("Physical tags cannot be negative.")
            dim = {15: 0, 1: 1, 2: 2}[kind]
            name = names.get((dim, physical), f"physical-{physical}") if physical else None
            if name:
                key = (dim, name)
                if key in groups_seen and groups_seen[key] != physical:
                    raise CaseError(f"Ambiguous physical group name {name!r}.")
                groups_seen[key] = physical
            if kind == 2:
                if len(triangles) == 40000:
                    raise CaseError("Triangle count exceeds 40,000.")
                a, b, c = xyz[indices, :2]
                if (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]) < 0:
                    indices[1], indices[2] = indices[2], indices[1]
                    reoriented += 1
                if name:
                    element_regions.setdefault(name, []).append(len(triangles))
                triangles.append(tuple(indices))
                triangle_ids.append(tag)
            elif name and kind == 1:
                edge_regions.setdefault(name, []).append(tuple(indices))
            elif name:
                node_regions.setdefault(name, []).append(indices[0])
        return MeshDefinition(name=path.stem, nodes=xyz[:, :2].tolist(), triangles=triangles,
                              node_regions=node_regions, edge_regions=edge_regions, element_regions=element_regions,
                              source_node_ids=node_ids, source_triangle_ids=triangle_ids,
                              source=MeshSource(file_name=path.name, sha256=hashlib.sha256(raw).hexdigest(),
                                                coordinate_units=units, plane_z_m=z0, reoriented_triangles=reoriented))
    except CaseError:
        raise
    except (ValueError, IndexError, OverflowError) as exc:
        raise CaseError(f"Invalid Gmsh 2.2 ASCII mesh: {exc}") from exc
