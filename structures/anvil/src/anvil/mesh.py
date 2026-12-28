"""Portable 2D TRI3 meshes and named regions, independent of supports/solvers."""

from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .models import CaseError, Record


def mesh_components(nodes, triangles):
    """Shared geometry checks for imported meshes and schema 1.0 solver cases."""
    points = np.asarray(nodes, dtype=float)
    n = len(points)
    if len({tuple(p) for p in nodes}) != n:
        raise ValueError("Coincident nodes are unsupported; merge them before solving.")
    seen, used, parents = set(), set(), list(range(n))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for tri in triangles:
        if len(set(tri)) != 3 or any(i < 0 or i >= n for i in tri):
            raise ValueError(f"Invalid triangle node indices: {tri}")
        key = tuple(sorted(tri))
        if key in seen:
            raise ValueError(f"Duplicate triangle: {tri}")
        seen.add(key)
        used.update(tri)
        p = points[list(tri)]
        a, b = p[1] - p[0], p[2] - p[0]
        area2 = a[0]*b[1] - a[1]*b[0]
        edge2 = max(a @ a, b @ b, (a-b) @ (a-b))
        if not np.isfinite(area2) or area2 <= 1e-12*edge2:
            raise ValueError(f"Triangle {tri} is degenerate or clockwise.")
        parents[root(tri[1])] = root(tri[0])
        parents[root(tri[2])] = root(tri[0])
    if len(used) != n:
        raise ValueError("Every node must belong to a triangle.")
    components = {}
    for i in range(n):
        components.setdefault(root(i), []).append(i)
    return points, list(components.values())


def boundary_edges(triangles):
    counts = {}
    for a, b, c in triangles:
        for edge in ((a, b), (b, c), (c, a)):
            key = tuple(sorted(edge))
            counts[key] = counts.get(key, 0) + 1
    if any(count > 2 for count in counts.values()):
        raise ValueError("Non-manifold mesh: an edge belongs to more than two triangles.")
    return {edge for edge, count in counts.items() if count == 1}


class MeshSource(Record):
    file_name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["gmsh-2.2-ascii"] = "gmsh-2.2-ascii"
    coordinate_units: Literal["m", "mm", "cm", "in"]
    plane_z_m: FiniteFloat
    reoriented_triangles: StrictInt = Field(ge=0)


class MeshDefinition(Record):
    schema_version: Literal["1.0"] = "1.0"
    name: str = Field(default="Imported mesh", min_length=1)
    units: Literal["SI"] = "SI"
    nodes: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=20000)
    triangles: list[tuple[StrictInt, StrictInt, StrictInt]] = Field(min_length=1, max_length=40000)
    node_regions: dict[str, list[StrictInt]] = Field(default_factory=dict)
    edge_regions: dict[str, list[tuple[StrictInt, StrictInt]]] = Field(default_factory=dict)
    element_regions: dict[str, list[StrictInt]] = Field(default_factory=dict)
    source: MeshSource | None = None
    source_node_ids: list[StrictInt] = Field(default_factory=list)
    source_triangle_ids: list[StrictInt] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_mesh(self):
        mesh_components(self.nodes, self.triangles)
        boundary = boundary_edges(self.triangles)
        for regions, kind in ((self.node_regions, "nodes"), (self.edge_regions, "edges"), (self.element_regions, "elements")):
            for name, members in regions.items():
                if not name.strip() or name != name.strip() or len(name) > 127 or any(ord(c) < 32 for c in name):
                    raise ValueError("Region names must contain 1–127 printable characters without surrounding whitespace.")
                if not members:
                    raise ValueError(f"Region {name!r} is empty.")
                keys = [tuple(sorted(e)) for e in members] if kind == "edges" else members
                if len(set(keys)) != len(keys):
                    raise ValueError(f"Region {name!r} has duplicate members.")
                if kind == "edges":
                    if any(e not in boundary for e in keys):
                        raise ValueError(f"Edge region {name!r} must contain mesh boundary edges only.")
                else:
                    limit = len(self.nodes) if kind == "nodes" else len(self.triangles)
                    if any(i < 0 or i >= limit for i in members):
                        raise ValueError(f"Region {name!r} has an invalid {kind} index.")
        for ids, count in ((self.source_node_ids, len(self.nodes)), (self.source_triangle_ids, len(self.triangles))):
            if ids and (len(ids) != count or len(set(ids)) != count or min(ids) <= 0):
                raise ValueError("Source IDs must be unique positive tags matching the mesh array length.")
        return self


def select_coordinate_region(mesh: MeshDefinition, *, name: str, kind: Literal["nodes", "edges"],
                              axis: Literal["x", "y"], value_m: float, tolerance_m: float) -> MeshDefinition:
    if kind not in {"nodes", "edges"} or axis not in {"x", "y"}:
        raise CaseError("Coordinate regions require nodes/edges and axis x/y.")
    if not np.isfinite([value_m, tolerance_m]).all() or tolerance_m <= 0:
        raise CaseError("Coordinate value must be finite and tolerance must be positive finite metres.")
    mesh = MeshDefinition.model_validate(mesh.model_dump())
    key = "node_regions" if kind == "nodes" else "edge_regions"
    data = mesh.model_dump()
    if name in data[key]:
        raise CaseError(f"Region {name!r} already exists; choose another name.")
    chosen = set(np.flatnonzero(abs(np.asarray(mesh.nodes)[:, 0 if axis == "x" else 1] - value_m) <= tolerance_m).tolist())
    members = sorted(chosen) if kind == "nodes" else sorted(e for e in boundary_edges(mesh.triangles) if set(e) <= chosen)
    if not members:
        raise CaseError("Coordinate selection is empty; check position and tolerance in metres.")
    data[key][name] = members
    return MeshDefinition.model_validate(data)


def read_mesh(path: str | Path) -> MeshDefinition:
    from .io import read_utf8_text
    return MeshDefinition.model_validate_json(read_utf8_text(path))


def write_mesh(mesh: MeshDefinition, path: str | Path, *, overwrite=False):
    from .io import write_json_record
    return write_json_record(MeshDefinition.model_validate(mesh.model_dump()), path, overwrite=overwrite)
