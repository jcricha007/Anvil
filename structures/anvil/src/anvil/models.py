"""Versioned SI contracts shared by CLI, GUI, and future Oxcart hosts."""

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictBool, StrictInt, model_validator


class CaseError(ValueError):
    """Invalid or unsupported analysis input."""


class SolveError(RuntimeError):
    """The backend could not produce a verified finite solution."""


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)


class Material(Record):
    name: str = Field(default="Isotropic material", min_length=1)
    young_modulus_pa: FiniteFloat = Field(gt=0)
    poisson_ratio: FiniteFloat = Field(gt=-1, lt=0.5)


class Constraint(Record):
    node: StrictInt = Field(ge=0)
    ux: StrictBool = False
    uy: StrictBool = False

    @model_validator(mode="after")
    def fixes_something(self):
        if not self.ux and not self.uy:
            raise ValueError("A constraint must fix ux, uy, or both to zero.")
        return self


class NodalLoad(Record):
    node: StrictInt = Field(ge=0)
    fx_n: FiniteFloat = 0.0
    fy_n: FiniteFloat = 0.0


class AnalysisCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    name: str = Field(default="Untitled analysis", min_length=1)
    units: Literal["SI"] = "SI"
    analysis: Literal["linear_static_plane_stress"] = "linear_static_plane_stress"
    material: Material
    thickness_m: FiniteFloat = Field(gt=0)
    # Node IDs are the zero-based list positions; triangles must be counterclockwise.
    nodes: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=20000)
    triangles: list[tuple[StrictInt, StrictInt, StrictInt]] = Field(min_length=1, max_length=40000)
    constraints: list[Constraint] = Field(min_length=1)
    loads: list[NodalLoad] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_mesh_and_supports(self):
        from .mesh import mesh_components
        points, components = mesh_components(self.nodes, self.triangles)
        n = len(points)
        for item in [*self.constraints, *self.loads]:
            if item.node >= n:
                raise ValueError(f"Unknown node {item.node}; node IDs range from 0 to {n - 1}.")
        for indices in components:
            coords = points[indices]
            length = float(np.ptp(coords, axis=0).max())
            local = (points - coords.mean(axis=0))/length
            members = set(indices)
            rows = []
            for c in self.constraints:
                if c.node in members:
                    x, y = local[c.node]
                    if c.ux:
                        rows.append([1, 0, -y])
                    if c.uy:
                        rows.append([0, 1, x])
            if not rows or np.linalg.matrix_rank(rows, tol=1e-10) < 3:
                raise ValueError("Each connected mesh component must restrain all three rigid-body modes.")
        return self


class AnalysisResult(Record):
    schema_version: Literal["1.0"] = "1.0"
    case_sha256: str
    case_name: str
    backend: str
    backend_version: str
    application_version: str
    units: Literal["SI"] = "SI"
    displacement_m: list[tuple[FiniteFloat, FiniteFloat]]
    # Reactions are zero at free DOFs. Each row corresponds to the input node ID.
    reaction_n: list[tuple[FiniteFloat, FiniteFloat]]
    # Constant, unsmoothed values for each input triangle: xx, yy, engineering xy.
    element_strain: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]]
    element_stress_pa: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]]
    element_von_mises_pa: list[FiniteFloat]
    max_displacement_m: FiniteFloat
    max_von_mises_pa: FiniteFloat
    strain_energy_j: FiniteFloat
    free_residual_relative: FiniteFloat
    force_balance_relative: FiniteFloat
    moment_balance_relative: FiniteFloat
    warnings: list[str] = Field(default_factory=list)
