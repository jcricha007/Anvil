"""Steady 3D conduction on conforming quadratic tetrahedra, in SI/Kelvin."""

from typing import Annotated, Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .solids import SolidMesh, FACES, EDGES
from .assemblies import BondedInterface, assembly_topology


class ThermalSolidBody(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    conductivity_w_mk: FiniteFloat = Field(gt=0, le=1e6)
    heat_source_w_m3: FiniteFloat = Field(default=0, ge=-1e12, le=1e12)
    elements: list[StrictInt] = Field(min_length=1, max_length=12000)


class SolidTemperature(Record):
    kind: Literal["temperature"] = "temperature"
    region: str
    temperature_k: FiniteFloat = Field(ge=0, le=10000)


class SolidHeatFlux(Record):
    kind: Literal["heat_flux"] = "heat_flux"
    region: str
    inward_flux_w_m2: FiniteFloat = Field(ge=-1e12, le=1e12)


class SolidConvection(Record):
    kind: Literal["convection"] = "convection"
    region: str
    coefficient_w_m2k: FiniteFloat = Field(gt=0, le=1e8)
    ambient_temperature_k: FiniteFloat = Field(ge=0, le=10000)


ThermalBoundary = Annotated[SolidTemperature | SolidHeatFlux | SolidConvection, Field(discriminator="kind")]


class SolidThermalCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["steady_thermal_solid"] = "steady_thermal_solid"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Steady thermal solid", min_length=1, max_length=200)
    mesh: SolidMesh
    bodies: list[ThermalSolidBody] = Field(min_length=1, max_length=8)
    interfaces: list[BondedInterface] = Field(default_factory=list, max_length=7)
    boundaries: list[ThermalBoundary] = Field(min_length=1, max_length=80)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @property
    def bonds(self):
        # Reuse the geometry/ownership topology gate from the bonded assembly.
        return self.interfaces

    @classmethod
    def validated(cls, value):
        return cls.model_validate(value.model_dump() if isinstance(value, cls) else value)

    @model_validator(mode="after")
    def valid(self):
        validate_thermal_domain(self)
        if not any(b.kind in {"temperature", "convection"} for b in self.boundaries):
            raise ValueError("A connected thermal solid needs prescribed temperature or positive convection to fix its temperature level.")
        return self


def validate_thermal_domain(self):
    """Shared geometry/ownership/boundary checks, independent of time storage."""
    if len({b.name for b in self.bodies}) != len(self.bodies):
        raise ValueError("Thermal body names must be unique.")
    if sorted(e for b in self.bodies for e in b.elements) != list(range(len(self.mesh.tetrahedra))):
        raise ValueError("Assign every thermal element to exactly one body.")
    x, t = np.asarray(self.mesh.nodes), np.asarray(self.mesh.tetrahedra)
    span = float(np.ptp(x, axis=0).max())
    expected = np.array([(x[t[:, a]] + x[t[:, b]])/2 for a, b in EDGES]).transpose(1, 0, 2)
    if np.max(abs(x[t[:, 4:]]-expected)) > 1e-9*span:
        raise ValueError("026 thermal solids require straight-sided quadratic tetrahedra.")
    topology = assembly_topology(self)
    interface_nodes = set()
    for bond in topology["bonds"]:
        nodes = set(bond["nodes"])
        if interface_nodes & nodes:
            raise ValueError("Intersecting thermal interfaces/junctions are outside this release.")
        interface_nodes |= nodes
    prescribed, assigned_faces = {}, set()
    for bc in self.boundaries:
        if bc.region not in self.mesh.face_regions:
            raise ValueError("Unknown thermal boundary face region.")
        faces = set(self.mesh.face_regions[bc.region])
        if faces & assigned_faces:
            raise ValueError("Each exterior face may have only one thermal boundary condition.")
        assigned_faces |= faces
        if bc.kind == "temperature":
            for node in self.mesh.region_nodes(bc.region):
                if node in interface_nodes:
                    raise ValueError("Prescribed temperatures at thermal interface nodes are not supported.")
                if node in prescribed and prescribed[node] != bc.temperature_k:
                    raise ValueError("Conflicting temperatures at a shared boundary node.")
                prescribed[node] = bc.temperature_k
    return self

def prescribed_temperatures(case):
    return {node: bc.temperature_k for bc in case.boundaries if bc.kind == "temperature"
            for node in case.mesh.region_nodes(bc.region)}
