"""Checked same-mesh steady thermal transfer into small-strain C3D10 elasticity."""

from typing import Literal
import hashlib
import math
import re
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, Material, CaseError
from .assemblies import AssemblyBody, BondedAssemblyCase, BondedInterface
from .solids import SolidSupport, SolidForce, SolidSurfaceLoad


class ExpansionMaterial(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    material: Material
    expansion_per_k: FiniteFloat = Field(ge=-1e-3, le=1e-3)


class RegionSupport(Record):
    region: str
    dofs: list[Literal[1, 2, 3]] = Field(min_length=1, max_length=3)


class ThermoelasticSetup(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["thermoelastic_setup"] = "thermoelastic_setup"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Sequential 3D thermoelasticity", min_length=1, max_length=200)
    reference_temperature_k: FiniteFloat = Field(ge=0, le=10000)
    materials: list[ExpansionMaterial] = Field(min_length=1, max_length=8)
    supports: list[SolidSupport] = Field(default_factory=list)
    support_regions: list[RegionSupport] = Field(default_factory=list)
    forces: list[SolidForce] = Field(default_factory=list)
    surface_loads: list[SolidSurfaceLoad] = Field(default_factory=list)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)


class ThermoelasticBody(AssemblyBody):
    expansion_per_k: FiniteFloat = Field(ge=-1e-3, le=1e-3)


class ThermoelasticCase(BondedAssemblyCase):
    kind: Literal["thermoelastic_solid"] = "thermoelastic_solid"
    bodies: list[ThermoelasticBody] = Field(min_length=1, max_length=8)
    bonds: list[BondedInterface] = Field(default_factory=list, max_length=7)
    reference_temperature_k: FiniteFloat = Field(ge=0, le=10000)
    temperature_k: list[FiniteFloat] = Field(min_length=10, max_length=30000)
    thermal_request_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    thermal_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def valid_temperature(self):
        from .solids import GAUSS, shape

        temperature = np.asarray(self.temperature_k)
        if (len(temperature) != len(self.mesh.nodes) or np.min(temperature) < 0
                or np.max(temperature) > 10000):
            raise ValueError("Supply one 0–10000 K temperature per original thermal mesh node.")
        samples = np.array([shape(q)[0] for q in GAUSS]) @ temperature[np.asarray(self.mesh.tetrahedra)].T
        if samples.min() < 0 or samples.max() > 10000:
            raise ValueError("Integration-point temperatures must remain in 0–10000 K.")
        for body in self.bodies:
            strain = abs(body.expansion_per_k * (samples[:, body.elements] - self.reference_temperature_k))
            if strain.max() > .01:
                raise ValueError("Thermal strain exceeds the 1% small-strain request limit.")
        return self


def prepare_thermoelastic_case(directory, setup):
    """Derive the mesh, partition and temperatures only from checked native evidence."""
    from .thermal_solid_archives import read_thermal_solid_run
    from .beam_archives import _bytes

    settings = ThermoelasticSetup.model_validate(setup.model_dump() if isinstance(setup, ThermoelasticSetup) else setup)
    source = read_thermal_solid_run(directory)
    thermal = source["case"]
    materials = {m.name: m for m in settings.materials}
    if len(materials) != len(settings.materials) or set(materials) != {b.name for b in thermal.bodies}:
        raise CaseError("Assign exactly one expansion material to every named thermal body.")
    fixed = {(s.node, d) for s in settings.supports for d in s.dofs}
    if len(fixed) != sum(len(s.dofs) for s in settings.supports):
        raise CaseError("Duplicate explicit support DOF.")
    for region in settings.support_regions:
        if region.region not in thermal.mesh.face_regions or len(set(region.dofs)) != len(region.dofs):
            raise CaseError("Select an existing support region and unique DOFs.")
        fixed.update((n, d) for n in thermal.mesh.region_nodes(region.region) for d in region.dofs)
    by_node = {}
    for node, dof in sorted(fixed):
        by_node.setdefault(node, []).append(dof)
    supports = [SolidSupport(node=node, dofs=dofs) for node, dofs in by_node.items()]
    return ThermoelasticCase(name=settings.name, mesh=thermal.mesh.model_copy(deep=True),
        bodies=[ThermoelasticBody(name=b.name, elements=b.elements,
            material=materials[b.name].material, expansion_per_k=materials[b.name].expansion_per_k)
            for b in thermal.bodies], bonds=thermal.interfaces,
        supports=supports, forces=settings.forces, surface_loads=settings.surface_loads,
        timeout_s=settings.timeout_s, reference_temperature_k=settings.reference_temperature_k,
        temperature_k=source["result"]["temperature_k"],
        thermal_request_sha256=source["report"]["request_sha256"],
        thermal_report_sha256=hashlib.sha256(_bytes(source["directory"] / "run.json", 128*1024)).hexdigest())


def validate_thermal_transfer(case, source, report_bytes):
    thermal = source["case"]
    if (case.thermal_request_sha256 != source["report"]["request_sha256"]
            or case.thermal_report_sha256 != hashlib.sha256(report_bytes).hexdigest()
            or case.mesh.model_dump() != thermal.mesh.model_dump()
            or [(b.name, b.elements) for b in case.bodies] != [(b.name, b.elements) for b in thermal.bodies]
            or case.bonds != thermal.interfaces
            or case.temperature_k != source["result"]["temperature_k"]):
        raise CaseError("Thermal transfer differs from its checked source: mesh, bodies, temperatures or identity changed.")


def render_thermoelastic_deck(case):
    from .calculix import render_solid_deck
    from .solids import applied_forces

    c = ThermoelasticCase.validated(case)
    deck = render_solid_deck(c.mechanical_case())
    if "*CLOAD\n" in deck:
        # Surface quadrature has exact zero corner weights in common patches.
        # BLAS roundoff must not create different byte-bound decks on reopening.
        # Quantize only the written nodal loads to 12 digits of the explicit
        # resultant scale; physical checks retain the unquantized request loads.
        scale = math.fsum(abs(v) for f in c.forces for v in f.force_n)
        scale += math.fsum(abs(v) for f in c.surface_loads for v in f.total_force_n)
        quantum = 10.**(math.floor(math.log10(scale))-11) if scale else 1.
        loads = applied_forces(c, include_pressure=False)
        rows = []
        for node, vector in enumerate(loads, 1):
            for dof, value in enumerate(vector, 1):
                rounded = round(float(value)/quantum)*quantum
                if rounded:
                    rows.append(f"{node}, {dof}, {rounded:.12e}")
        block = "*CLOAD\n"+"\n".join(rows)+"\n" if rows else ""
        deck = re.sub(r"^\*CLOAD\n.*?(?=^\*)", lambda _: block, deck, flags=re.M|re.S)
    start, end = deck.index("*MATERIAL, NAME=ISOTROPIC"), deck.index("*BOUNDARY")
    lines = []
    for i, body in enumerate(c.bodies, 1):
        lines.append(f"*ELSET, ELSET=BODY_{i}")
        ids = [str(e+1) for e in body.elements]
        lines.extend(", ".join(ids[j:j+16]) for j in range(0, len(ids), 16))
        lines.extend([f"*MATERIAL, NAME=MATERIAL_{i}", "*ELASTIC",
            f"{body.material.young_modulus_pa:.12e}, {body.material.poisson_ratio:.12e}",
            f"*EXPANSION, TYPE=ISO, ZERO={c.reference_temperature_k:.12e}",
            f"{body.expansion_per_k:.12e}",
            f"*SOLID SECTION, ELSET=BODY_{i}, MATERIAL=MATERIAL_{i}"])
    # ZERO alone does not set stress-free temperature: constant-alpha strain is
    # alpha*(T-T_initial). One explicit common initial temperature also avoids
    # contradictory initial values on shared interface nodes.
    lines.extend(["*INITIAL CONDITIONS, TYPE=TEMPERATURE",
                  f"ALLN, {c.reference_temperature_k:.12e}"])
    deck = deck[:start] + "\n".join(lines) + "\n" + deck[end:]
    temperature = "*TEMPERATURE\n" + "\n".join(f"{n+1}, {v:.12e}" for n, v in enumerate(c.temperature_k)) + "\n"
    return deck.replace("*END STEP", temperature + "*END STEP")


def solve_thermoelastic(case, thermal_directory, root="runs", *, executable=None, cancel_event=None):
    from .calculix import _solve_static
    from .thermoelastic_results import thermoelastic_result
    from .thermoelastic_archives import thermal_source_bytes, write_thermal_source
    from .nonlinear_archives import _outside

    c = ThermoelasticCase.validated(case)
    _outside(thermal_directory, root)
    evidence = thermal_source_bytes(c, thermal_directory)
    return _solve_static(c, root, deck=render_thermoelastic_deck(c), check_result=thermoelastic_result,
        kind="thermoelastic_solid_run", prefix="thermoelastic", executable=executable,
        timeout_s=c.timeout_s, cancel_event=cancel_event,
        prepare_run=lambda folder: write_thermal_source(folder / "thermal-source.zip", c, evidence))


def export_thermoelastic_input(case, thermal_directory, root="runs"):
    from .engineering_runs import new_run, seal_run
    from .thermoelastic_archives import thermal_source_bytes, write_thermal_source
    from .nonlinear_archives import _outside
    from .io import case_digest

    c = ThermoelasticCase.validated(case)
    _outside(thermal_directory, root)
    evidence = thermal_source_bytes(c, thermal_directory)
    folder = new_run(c, root, "thermoelastic-input")
    write_thermal_source(folder / "thermal-source.zip", c, evidence)
    (folder / "model.inp").write_bytes(render_thermoelastic_deck(c).encode("ascii"))
    seal_run(folder, dict(kind="thermoelastic_solid_input", status="export_only", passed=False,
        request_sha256=case_digest(c), native_solver_executed=False))
    return folder
