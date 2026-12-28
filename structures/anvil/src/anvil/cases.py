"""Original parametric mesh and benchmark builders, in metres and newtons."""

import math
from typing import Literal

from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .models import AnalysisCase, CaseError, Constraint, Material, NodalLoad, Record


class PlateDefinition(Record):
    """A reproducible geometry/load recipe, separate from mesh case schema 1.0."""

    length_m: FiniteFloat = Field(default=0.5, gt=0)
    height_m: FiniteFloat = Field(default=0.1, gt=0)
    thickness_m: FiniteFloat = Field(default=0.005, gt=0)
    young_modulus_pa: FiniteFloat = Field(default=70e9, gt=0)
    poisson_ratio: FiniteFloat = Field(default=0.33, gt=-1, lt=0.5)
    nx: StrictInt = Field(default=24, ge=1)
    ny: StrictInt = Field(default=6, ge=1)
    force_n: FiniteFloat = -100.0
    mode: Literal["cantilever", "tension"] = "cantilever"

    @model_validator(mode="after")
    def within_mesh_budget(self):
        if not mesh_fits(self.nx, self.ny):
            raise ValueError("Mesh limit: 20,000 nodes and 40,000 triangles.")
        return self

    def to_case(self) -> AnalysisCase:
        return rectangular_case(**self.model_dump())


def mesh_fits(nx: int, ny: int) -> bool:
    return (nx + 1)*(ny + 1) <= 20000 and 2*nx*ny <= 40000


def rectangular_case(*, length_m=0.5, height_m=0.1, thickness_m=0.005,
                     young_modulus_pa=70e9, poisson_ratio=0.33,
                     nx=24, ny=6, force_n=-100.0, mode="cantilever") -> AnalysisCase:
    """Structured TRI3 plate, with consistent trapezoidal end-edge loading.

    cantilever: left edge clamped, total end force in y.
    tension: left ux restrained and lower-left uy fixed, total end force in x.
    Tension permits Poisson contraction and has an exact constant-stress solution.
    """
    if mode not in {"cantilever", "tension"}:
        raise CaseError(f"Unknown demo mode: {mode}")
    if any(not math.isfinite(x) or x <= 0 for x in (length_m, height_m, thickness_m)):
        raise CaseError("Length, height, and thickness must be positive finite metres.")
    if any(type(x) is not int or x < 1 for x in (nx, ny)):
        raise CaseError("Mesh divisions nx and ny must be positive integers.")
    if not mesh_fits(nx, ny):
        raise CaseError("Initial release mesh limit: 20,000 nodes and 40,000 triangles.")
    if not math.isfinite(force_n):
        raise CaseError("Force must be finite newtons.")
    nodes = [(length_m*i/nx, height_m*j/ny) for j in range(ny + 1) for i in range(nx + 1)]
    triangles = []
    for j in range(ny):
        for i in range(nx):
            a = j*(nx + 1) + i
            b, d, c = a + 1, a + nx + 1, a + nx + 2
            triangles.extend([(a, b, c), (a, c, d)])
    constraints = [Constraint(node=j*(nx + 1), ux=True,
                              uy=mode == "cantilever" or j == 0) for j in range(ny + 1)]
    loads = []
    for j in range(ny + 1):
        f = force_n/ny*(0.5 if j in (0, ny) else 1)
        loads.append(NodalLoad(node=j*(nx + 1) + nx,
                               fx_n=f if mode == "tension" else 0,
                               fy_n=f if mode == "cantilever" else 0))
    return AnalysisCase(name=f"Rectangular plate — {mode}",
                        material=Material(name="User isotropic material",
                                          young_modulus_pa=young_modulus_pa,
                                          poisson_ratio=poisson_ratio),
                        thickness_m=thickness_m, nodes=nodes, triangles=triangles,
                        constraints=constraints, loads=loads)
