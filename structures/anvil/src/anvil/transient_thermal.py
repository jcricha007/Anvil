"""Bounded SI transient conduction contracts and exact tetra10 heat storage."""

from math import factorial
from typing import Annotated, Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError, SolveError
from .solids import SolidMesh, EDGES
from .assemblies import BondedInterface, assembly_topology
from .thermal_solids import (
    ThermalSolidBody,
    ThermalBoundary,
    SolidThermalCase,
    validate_thermal_domain,
)
from .thermal_solid_results import thermal_balance_fields
from .io import case_digest

History = Annotated[list[FiniteFloat], Field(min_length=2, max_length=81)]


class TransientBody(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    conductivity_w_mk: FiniteFloat = Field(gt=0, le=1e6)
    density_kg_m3: FiniteFloat = Field(gt=0, le=1e6)
    specific_heat_j_kgk: FiniteFloat = Field(gt=0, le=1e7)
    heat_source_w_m3: History
    elements: list[StrictInt] = Field(min_length=1, max_length=12000)


class TransientTemperature(Record):
    kind: Literal["temperature"] = "temperature"
    region: str
    temperature_k: History


class TransientHeatFlux(Record):
    kind: Literal["heat_flux"] = "heat_flux"
    region: str
    inward_flux_w_m2: History


class TransientConvection(Record):
    kind: Literal["convection"] = "convection"
    region: str
    coefficient_w_m2k: FiniteFloat = Field(gt=0, le=1e8)
    ambient_temperature_k: History


TransientBoundary = Annotated[
    TransientTemperature | TransientHeatFlux | TransientConvection,
    Field(discriminator="kind"),
]


class ThermalInstant(SolidThermalCase):
    """Internal instantaneous fields; storage removes the steady anchor rule."""

    kind: Literal["transient_thermal_instant"] = "transient_thermal_instant"
    boundaries: list[ThermalBoundary] = Field(default_factory=list, max_length=80)

    @model_validator(mode="after")
    def valid(self):
        return validate_thermal_domain(self)


def history_field(boundary):
    return {
        "temperature": "temperature_k",
        "heat_flux": "inward_flux_w_m2",
        "convection": "ambient_temperature_k",
    }[boundary.kind]


class TransientThermalCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["transient_thermal_solid"] = "transient_thermal_solid"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Transient thermal solid", min_length=1, max_length=200)
    mesh: SolidMesh
    bodies: list[TransientBody] = Field(min_length=1, max_length=8)
    interfaces: list[BondedInterface] = Field(default_factory=list, max_length=7)
    boundaries: list[TransientBoundary] = Field(default_factory=list, max_length=80)
    time_points_s: list[FiniteFloat] = Field(min_length=2, max_length=81)
    initial_temperature_k: FiniteFloat = Field(ge=0, le=10000)
    integration: Literal["backward_euler"] = "backward_euler"
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @property
    def bonds(self):
        return self.interfaces

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    def instant(self, index):
        if not 0 <= index < len(self.time_points_s):
            raise CaseError("Thermal time index is outside this history.")
        boundaries = []
        for bc in self.boundaries:
            d = bc.model_dump()
            key = history_field(bc)
            d[key] = d[key][index]
            boundaries.append(d)
        return ThermalInstant(
            name=self.name,
            mesh=self.mesh,
            interfaces=self.interfaces,
            timeout_s=self.timeout_s,
            boundaries=boundaries,
            bodies=[
                ThermalSolidBody(
                    name=b.name,
                    conductivity_w_mk=b.conductivity_w_mk,
                    heat_source_w_m3=b.heat_source_w_m3[index],
                    elements=b.elements,
                )
                for b in self.bodies
            ],
        )

    @model_validator(mode="after")
    def valid(self):
        times = np.array(self.time_points_s)
        if times[0] != 0 or times[-1] > 1e9 or np.min(np.diff(times)) < 1e-8:
            raise ValueError(
                "Use increasing times from 0, steps >= 1e-8 s and final time <= 1e9 s."
            )
        histories = [b.heat_source_w_m3 for b in self.bodies]
        histories += [getattr(b, history_field(b)) for b in self.boundaries]
        if any(len(values) != len(times) for values in histories):
            raise ValueError(
                "Every source/boundary history needs one value at every time point, including t=0."
            )
        if any(abs(v) > 1e12 for b in self.bodies for v in b.heat_source_w_m3):
            raise ValueError("Volumetric source exceeds the thermal limit.")
        # Bound reconstructed results as well as the native VTU inventory.
        if len(self.mesh.tetrahedra) * (len(times) - 1) > 120000:
            raise ValueError("Transient element-step budget exceeded (120000).")
        for i in range(len(times)):
            self.instant(i)
        if any(
            b.kind == "temperature" and b.temperature_k[0] != self.initial_temperature_k
            for b in self.boundaries
        ):
            raise ValueError(
                "Prescribed temperature at t=0 must equal the uniform initial temperature."
            )
        return self


def tetra10_capacity_reference():
    """Exact integral of Ni Nj over the reference tetrahedron (volume 1/6).

    Integral(prod Li**ai) = prod(ai!)/(3+sum(ai))!. This degree-four
    consistent matrix avoids the rank-deficient four-point stiffness rule.
    """
    polynomials = []
    for i in range(4):
        a, b = [0] * 4, [0] * 4
        a[i], b[i] = 2, 1
        polynomials.append([(2, a), (-1, b)])
    for i, j in EDGES:
        a = [0] * 4
        a[i] = a[j] = 1
        polynomials.append([(4, a)])
    mass = np.zeros((10, 10))
    for i, p in enumerate(polynomials):
        for j, q in enumerate(polynomials):
            for a, ap in p:
                for b, bp in q:
                    powers = [x + y for x, y in zip(ap, bp)]
                    mass[i, j] += (
                        a
                        * b
                        * np.prod([factorial(x) for x in powers])
                        / factorial(3 + sum(powers))
                    )
    return mass


CAPACITY_REFERENCE = tetra10_capacity_reference()


def storage_rates(case, previous, current, dt):
    """Return consistent nodal storage W by body and energy change J by body."""
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    delta = np.asarray(current) - np.asarray(previous)
    if (
        delta.shape != (len(x),)
        or not np.isfinite(delta).all()
        or not np.isfinite(dt)
        or dt <= 0
    ):
        raise SolveError("Invalid transient temperature increment or timestep.")
    rate = np.zeros((len(case.bodies), len(x)))
    owners = assembly_topology(case)["owners"]
    for e, nodes in enumerate(t):
        xyz = x[nodes[:4]]
        determinant = np.linalg.det((xyz[1:] - xyz[0]).T)
        body = case.bodies[owners[e]]
        local = (
            determinant
            * body.density_kg_m3
            * body.specific_heat_j_kgk
            * (CAPACITY_REFERENCE @ delta[nodes])
            / dt
        )
        np.add.at(rate[owners[e]], nodes, local)
    return rate, rate.sum(axis=1) * dt


def transient_result(case, temperatures):
    c = TransientThermalCase.validated(case)
    if len(temperatures) != len(c.time_points_s) - 1:
        raise SolveError("Missing or extra native thermal timesteps.")
    previous = np.full(len(c.mesh.nodes), c.initial_temperature_k)
    energy, integrated_heat, accumulated_limit = (
        np.zeros(len(c.bodies)) for _ in range(3)
    )
    global_heat, global_limit = 0.0, 0.0
    rows = []
    for i, current in enumerate(temperatures, 1):
        current = np.asarray(current, dtype=float)
        dt = c.time_points_s[i] - c.time_points_s[i - 1]
        storage, delta_energy = storage_rates(c, previous, current, dt)
        r = thermal_balance_fields(
            c.instant(i), dict(temperature_k=current), storage_w=storage
        )
        r.update(
            kind="transient_thermal_step",
            request_sha256=case_digest(c),
            step=i,
            time_s=c.time_points_s[i],
            dt_s=dt,
            stored_heat_rate_w=float(storage.sum()),
        )
        energy += delta_energy
        heat = np.array(
            [
                b["generated_heat_w"]
                + b["natural_boundary_heat_into_body_w"]
                + b["prescribed_temperature_heat_into_body_w"]
                + b["interface_heat_into_body_w"]
                for b in r["bodies"]
            ]
        )
        integrated_heat += heat * dt
        accumulated_limit += r["check_limits"]["heat_balance_error_w"] * dt
        global_heat += (
            r["generated_heat_w"]
            + r["natural_boundary_heat_into_solid_w"]
            + r["prescribed_temperature_heat_total_w"]
        ) * dt
        global_limit += r["check_limits"]["heat_balance_error_w"] * dt
        for j, body in enumerate(r["bodies"]):
            body.update(
                stored_energy_change_j=float(energy[j]),
                integrated_heat_into_body_j=float(integrated_heat[j]),
            )
            key = "body_" + body["name"] + "_integrated_energy_error_j"
            r["checks"][key] = abs(float(energy[j] - integrated_heat[j]))
            r["check_limits"][key] = float(accumulated_limit[j])
        r.update(
            stored_energy_change_j=float(energy.sum()),
            integrated_heat_into_solid_j=global_heat,
        )
        r["checks"]["integrated_energy_error_j"] = abs(
            float(energy.sum() - global_heat)
        )
        r["check_limits"]["integrated_energy_error_j"] = global_limit
        r["passed"] = all(
            np.isfinite(v) and v <= r["check_limits"][k] for k, v in r["checks"].items()
        )
        r.pop("warnings")
        rows.append(r)
        previous = current
    return dict(
        schema_version="1.0",
        kind="transient_thermal_result",
        units="SI",
        request_sha256=case_digest(c),
        integration="backward_euler",
        initial_temperature_k=c.initial_temperature_k,
        steps=rows,
        passed=all(r["passed"] for r in rows),
        warnings=[
            "Transient isotropic conduction; constant density, heat capacity and conductivity per body; perfect thermal interfaces.",
            "Backward Euler (BDF1), consistent tetra10 heat capacity, no mass lumping or adaptive timesteps. All prescribed times are retained.",
            "Histories are piecewise linear; loads are evaluated at the end of each step. Integrated heat uses the same right-endpoint rule.",
            "Stored energy is relative to the common uniform initial temperature. Positive heat enters the named body.",
            "Flux is recovered at four integration points from native temperature, not a native flux result. No radiation, phase change or thermal contact resistance.",
            "Discrete heat balance is checked at every step. Time and mesh sensitivity remain separate from conservation and material qualification.",
        ],
    )
