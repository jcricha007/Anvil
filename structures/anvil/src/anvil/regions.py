"""Compile named supports/loads into the unchanged schema 1.0 solver case."""

from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictBool, model_validator

from .mesh import MeshDefinition
from .models import AnalysisCase, CaseError, Constraint, Material, NodalLoad, Record


class RegionSupport(Record):
    name: str = Field(min_length=1)
    region_kind: Literal["nodes", "edges"]
    region: str
    ux: StrictBool = True
    uy: StrictBool = True

    @model_validator(mode="after")
    def fixes_something(self):
        if not self.ux and not self.uy:
            raise ValueError("A support must fix ux, uy, or both.")
        return self


class EdgeForce(Record):
    name: str = Field(min_length=1)
    region: str
    total_fx_n: FiniteFloat = 0
    total_fy_n: FiniteFloat = 0


class EdgeTraction(Record):
    name: str = Field(min_length=1)
    region: str
    tx_pa: FiniteFloat = 0
    ty_pa: FiniteFloat = 0


class PointForce(Record):
    name: str = Field(min_length=1)
    region: str
    fx_n_per_node: FiniteFloat = 0
    fy_n_per_node: FiniteFloat = 0


class RegionSetup(Record):
    schema_version: Literal["1.0"] = "1.0"
    material: Material = Field(default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.33))
    thickness_m: FiniteFloat = Field(default=0.005, gt=0)
    supports: list[RegionSupport] = Field(default_factory=list)
    edge_forces: list[EdgeForce] = Field(default_factory=list)
    edge_tractions: list[EdgeTraction] = Field(default_factory=list)
    point_forces: list[PointForce] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_assignment_names(self):
        names = [a.name for a in [*self.supports, *self.edge_forces, *self.edge_tractions, *self.point_forces]]
        if len(set(names)) != len(names):
            raise ValueError("Support/load assignment names must be unique.")
        return self


class MeshProject(Record):
    schema_version: Literal["1.0"] = "1.0"
    name: str = Field(default="Imported mesh analysis", min_length=1)
    mesh: MeshDefinition
    setup: RegionSetup = Field(default_factory=RegionSetup)

    @model_validator(mode="after")
    def check_references(self):
        for support in self.setup.supports:
            regions = self.mesh.node_regions if support.region_kind == "nodes" else self.mesh.edge_regions
            if support.region not in regions:
                raise ValueError(f"Support {support.name!r} references unknown {support.region_kind} region {support.region!r}.")
        for load in [*self.setup.edge_forces, *self.setup.edge_tractions]:
            if load.region not in self.mesh.edge_regions:
                raise ValueError(f"Load {load.name!r} references unknown boundary-edge region {load.region!r}.")
        for load in self.setup.point_forces:
            if load.region not in self.mesh.node_regions:
                raise ValueError(f"Load {load.name!r} references unknown node region {load.region!r}.")
        return self


def build_region_case(project: MeshProject | dict) -> AnalysisCase:
    project = MeshProject.model_validate(project.model_dump() if isinstance(project, MeshProject) else project)
    mesh, setup = project.mesh, project.setup
    if not setup.supports:
        raise CaseError("No supports assigned. Assign named support regions before building an analysis case.")
    fixed = np.zeros((len(mesh.nodes), 2), dtype=bool)
    forces = np.zeros((len(mesh.nodes), 2))
    xy = np.asarray(mesh.nodes)
    for support in setup.supports:
        ids = mesh.node_regions[support.region] if support.region_kind == "nodes" else sorted({n for edge in mesh.edge_regions[support.region] for n in edge})
        fixed[ids] |= (support.ux, support.uy)
    for load in [*setup.edge_forces, *setup.edge_tractions]:
        edges = np.asarray(mesh.edge_regions[load.region], dtype=int)
        lengths = np.linalg.norm(xy[edges[:, 1]] - xy[edges[:, 0]], axis=1)
        if isinstance(load, EdgeForce):
            line_force = np.array([load.total_fx_n, load.total_fy_n])/lengths.sum()
        else:
            line_force = np.array([load.tx_pa, load.ty_pa])*setup.thickness_m
        # Integral N_i * q ds for a straight two-node boundary: L*q/2 each.
        contributions = lengths[:, None]*line_force/2
        np.add.at(forces, edges[:, 0], contributions)
        np.add.at(forces, edges[:, 1], contributions)
    for load in setup.point_forces:
        forces[mesh.node_regions[load.region]] += (load.fx_n_per_node, load.fy_n_per_node)
    return AnalysisCase(name=project.name, material=setup.material, thickness_m=setup.thickness_m,
                        nodes=mesh.nodes, triangles=mesh.triangles,
                        constraints=[Constraint(node=i, ux=bool(f[0]), uy=bool(f[1])) for i, f in enumerate(fixed) if f.any()],
                        loads=[NodalLoad(node=i, fx_n=float(f[0]), fy_n=float(f[1])) for i, f in enumerate(forces) if f.any()])


def read_mesh_project(path: str | Path) -> MeshProject:
    from .io import read_utf8_text
    return MeshProject.model_validate_json(read_utf8_text(path))


def write_mesh_project(project: MeshProject, path: str | Path, *, overwrite=False):
    from .io import write_json_record
    return write_json_record(MeshProject.model_validate(project.model_dump()), path, overwrite=overwrite)
