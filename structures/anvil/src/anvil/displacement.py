"""Native linear elasticity with prescribed translational displacements.

The legacy solid/assembly schemas stay unchanged. This separate request binds
each actuator value to an already constrained DOF; no eigen/nonlinear route
silently inherits new boundary semantics.
"""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .solids import SolidCase, applied_forces
from .assemblies import BondedAssemblyCase, render_assembly_deck
from .calculix import render_solid_deck, CHECK_TOLERANCE
from .io import case_digest


class PrescribedDof(Record):
    node: StrictInt = Field(ge=0)
    dof: StrictInt = Field(ge=1, le=3)
    value_m: FiniteFloat


class DisplacementRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["displacement_static"] = "displacement_static"
    case: SolidCase | BondedAssemblyCase = Field(discriminator="kind")
    prescribed: list[PrescribedDof] = Field(default_factory=list, max_length=90000)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @property
    def mesh(self):
        return self.case.mesh

    @model_validator(mode="after")
    def supported(self):
        fixed = {(s.node, d) for s in self.case.supports for d in s.dofs}
        keys = [(p.node, p.dof) for p in self.prescribed]
        if len(set(keys)) != len(keys) or not set(keys) <= fixed:
            raise ValueError("Prescribed DOFs must be unique and present in supports.")
        return self

    def require_excitation(self):
        if not any(p.value_m for p in self.prescribed) and not np.any(
            applied_forces(self.case)
        ):
            raise ValueError("Provide a nonzero force or prescribed displacement.")
        return self

    def targets(self):
        values = np.zeros((len(self.mesh.nodes), 3))
        for p in self.prescribed:
            values[p.node, p.dof - 1] = p.value_m
        return values


def render_displacement_deck(request):
    r = DisplacementRequest.validated(request)
    deck = (
        render_assembly_deck(r.case)
        if isinstance(r.case, BondedAssemblyCase)
        else render_solid_deck(r.case)
    )
    # CalculiX 2.23 section 7.4.2 requires nonzero BCs INSIDE the step.
    rows = [
        f"{p.node + 1}, {p.dof}, {p.dof}, {p.value_m:.12e}"
        for p in r.prescribed
        if p.value_m != 0
    ]
    if rows:
        marker = "*STATIC\n1., 1., 1.e-6, 1.\n"
        assert deck.count(marker) == 1
        deck = deck.replace(marker, marker + "*BOUNDARY\n" + "\n".join(rows) + "\n")
    return deck


def displacement_result(request, raw):
    from .solid_results import solid_result
    from .assembly_results import assembly_result

    r = request
    target = r.targets()
    result = (
        assembly_result(r.case, raw, prescribed=target)
        if isinstance(r.case, BondedAssemblyCase)
        else solid_result(r.case, raw, prescribed=target)
    )
    strain = np.asarray(raw["ip_strain_tensor"])
    tensors = np.zeros(strain.shape[:2] + (3, 3))
    for col, (a, b) in enumerate(((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))):
        tensors[..., a, b] = tensors[..., b, a] = strain[..., col]
    maximum = float(np.max(np.abs(np.linalg.eigvalsh(tensors))))
    # This release is a small-strain elastic workflow, not a failure criterion.
    force_work = 0.5 * float(
        np.sum(applied_forces(r.case) * np.asarray(result["displacement_m"]))
    )
    support_work = 0.5 * float(np.sum(np.asarray(result["reaction_n"]) * target))
    result.update(
        kind="displacement_static_result",
        request_sha256=case_digest(r),
        prescribed_displacement_m=target.tolist(),
        applied_force_work_j=force_work,
        prescribed_reaction_work_j=support_work,
        maximum_principal_strain=maximum,
        strain_envelope_passed=maximum <= 0.01,
        passed=maximum <= 0.01
        and all(v <= CHECK_TOLERANCE for v in result["checks"].values()),
    )
    result["warnings"] += [
        "Prescribed translations are physical; reactions are support/actuator forces on the model.",
        "Work assumes a proportional ramp of forces and prescribed displacements from zero in linear elasticity.",
        "At most 1% absolute principal infinitesimal strain; no contact, plasticity, finite rotation or failure qualification.",
    ]
    return result


def solve_displacement(request, root="runs", *, executable=None, cancel_event=None):
    from .calculix import _solve_static

    r = DisplacementRequest.validated(request).require_excitation()
    if cancel_event is not None and cancel_event.is_set():
        raise CaseError("Displacement job cancelled before native execution.")
    return _solve_static(
        r,
        root,
        deck=render_displacement_deck(r),
        check_result=displacement_result,
        kind="displacement_static_run",
        prefix="displacement",
        executable=executable,
        timeout_s=r.timeout_s,
        cancel_event=cancel_event,
    )


def read_displacement_run(directory, *, expected_report=None):
    from .solid_archives import _read_static_run
    from .solid_nonlinear import matches_dead_force_deck

    loaded = _read_static_run(
        directory,
        case_type=DisplacementRequest,
        render_deck=render_displacement_deck,
        check_result=displacement_result,
        kind="displacement_static_run",
        compare_deck=lambda r, a, b: matches_dead_force_deck(r.case, a, b),
    )
    root, report = loaded["directory"], loaded["report"]
    if expected_report is not None and report != expected_report:
        raise CaseError("Displacement archive changed since review; reopen it.")
    if any(
        report.get(k) is not True
        for k in ("passed", "native_solver_executed", "native_solver_completed")
    ):
        raise CaseError("Invalid displacement archive completion flags.")
    actual = set()
    for p in root.rglob("*"):
        if p.is_symlink():
            raise CaseError("Linked displacement archive artifact.")
        if p.is_file() and p != root / "run.json":
            actual.add(p.relative_to(root).as_posix())
    if actual != report["files"].keys():
        raise CaseError("Unlisted displacement archive artifact.")
    loaded["request"] = loaded["case"]
    loaded["case"] = loaded["request"].case
    return loaded
