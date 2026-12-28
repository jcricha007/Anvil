"""Original conforming uniform TRI3 subdivision with explicit region semantics."""

import hashlib
import json
from typing import Literal

import numpy as np
from pydantic import Field, StrictInt

from .mesh import MeshDefinition
from .models import CaseError, Record
from .regions import MeshProject


def mesh_digest(mesh: MeshDefinition) -> str:
    content = json.dumps(mesh.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def mesh_edges(mesh: MeshDefinition) -> list[tuple[int, int]]:
    return sorted({tuple(sorted(edge)) for a, b, c in mesh.triangles for edge in ((a, b), (b, c), (c, a))})


def refinement_counts(mesh: MeshDefinition) -> tuple[int, int]:
    """Predict the next mesh without allocating child coordinates/connectivity."""
    return len(mesh.nodes) + len(mesh_edges(mesh)), 4*len(mesh.triangles)


def refinement_fits(mesh: MeshDefinition) -> bool:
    nodes, triangles = refinement_counts(mesh)
    return nodes <= 20000 and triangles <= 40000


class RefinementMap(Record):
    schema_version: Literal["1.0"] = "1.0"
    method: Literal["uniform-tri3-midpoint"] = "uniform-tri3-midpoint"
    parent_mesh_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    child_mesh_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_node_count: StrictInt = Field(ge=3, le=20000)
    # New node parent_node_count + i is the midpoint of midpoint_edges[i].
    midpoint_edges: list[tuple[StrictInt, StrictInt]] = Field(max_length=20000)
    # Parent triangle i produces child triangles 4*i through 4*i+3.
    children_per_triangle: Literal[4] = 4


def refine_project(project: MeshProject | dict) -> tuple[MeshProject, RefinementMap]:
    project = MeshProject.model_validate(project.model_dump() if isinstance(project, MeshProject) else project)
    mesh = project.mesh
    if not refinement_fits(mesh):
        raise CaseError("Next mesh would exceed 20,000 nodes or 40,000 triangles; refinement not allocated.")
    edges = mesh_edges(mesh)
    n = len(mesh.nodes)
    midpoint = {edge: n + i for i, edge in enumerate(edges)}
    xy = np.asarray(mesh.nodes)
    nodes = [*mesh.nodes, *((xy[a]/2 + xy[b]/2).tolist() for a, b in edges)]
    triangles = []
    def mid(a, b):
        return midpoint[tuple(sorted((a, b)))]
    for a, b, c in mesh.triangles:
        ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
        triangles.extend([(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)])
    groups = {name: [part for a, b in members for part in ((a, mid(a, b)), (mid(a, b), b))]
              for name, members in mesh.edge_regions.items()}
    child = MeshDefinition(name=mesh.name, nodes=nodes, triangles=triangles,
        node_regions=mesh.node_regions, edge_regions=groups,
        element_regions={name: [4*i+j for i in members for j in range(4)] for name, members in mesh.element_regions.items()})
    # Derived nodes/elements do not have Gmsh tags. The study retains the base
    # project/source and hashes each parent/child mesh rather than inventing tags.
    mapping = RefinementMap(parent_mesh_sha256=mesh_digest(mesh), child_mesh_sha256=mesh_digest(child),
                            parent_node_count=n, midpoint_edges=edges)
    result = MeshProject(name=project.name, mesh=child, setup=project.setup)
    return result, mapping
