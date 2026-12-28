"""Mesh-bound selections, editable bonded materials and reusable static cases."""

from typing import Literal
from copy import deepcopy
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, CaseError
from .solids import SolidMesh, SolidCase, SolidSupport, SolidForce, SolidSurfaceLoad
from .assemblies import AssemblyBody, BondedInterface, BondedAssemblyCase
from .displacement import DisplacementRequest, PrescribedDof
from .io import case_digest

NAME = r"^[A-Za-z][A-Za-z0-9_-]*$"


class NamedSelection(Record):
    nodes: list[StrictInt] = Field(default_factory=list, max_length=30000)
    faces: list[tuple[StrictInt, StrictInt]] = Field(
        default_factory=list, max_length=48000
    )

    @model_validator(mode="after")
    def one_kind(self):
        if bool(self.nodes) == bool(self.faces):
            raise ValueError("A named selection needs either nodes or exterior faces.")
        if len(set(self.nodes)) != len(self.nodes) or len(set(self.faces)) != len(
            self.faces
        ):
            raise ValueError("Duplicate named selection entries.")
        return self


class BoundaryAssignment(Record):
    name: str = Field(pattern=NAME, min_length=1, max_length=40)
    selection: str
    displacement_m: tuple[FiniteFloat | None, FiniteFloat | None, FiniteFloat | None]

    @model_validator(mode="after")
    def at_least_one(self):
        if all(v is None for v in self.displacement_m):
            raise ValueError(
                "Select at least one constrained translation; blank axes are free."
            )
        return self


class RegionLoad(Record):
    selection: str
    total_force_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0, 0, 0)
    pressure_pa: FiniteFloat = 0

    @model_validator(mode="after")
    def load_kind(self):
        if bool(self.pressure_pa) == bool(any(self.total_force_n)):
            raise ValueError("Specify one nonzero resultant force or inward pressure.")
        return self


class StructuralLoadCase(Record):
    name: str = Field(pattern=NAME, min_length=1, max_length=40)
    boundaries: list[BoundaryAssignment] = Field(min_length=1, max_length=100)
    loads: list[RegionLoad] = Field(default_factory=list, max_length=100)
    factors: list[FiniteFloat] = Field(
        default_factory=lambda: [1.0], min_length=1, max_length=8
    )

    @model_validator(mode="after")
    def names_and_factors(self):
        names = [b.name for b in self.boundaries]
        if len(set(names)) != len(names):
            raise ValueError("Boundary names must be unique in each case.")
        if any(not 0 < f <= 100 for f in self.factors) or any(
            a >= b for a, b in zip(self.factors, self.factors[1:])
        ):
            raise ValueError("Case factors must strictly increase within (0, 100].")
        return self


class StructuralProject(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["structural_project"] = "structural_project"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Structural project", min_length=1, max_length=200)
    mesh: SolidMesh
    mesh_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bodies: list[AssemblyBody] = Field(min_length=1, max_length=8)
    bonds: list[BondedInterface] = Field(default_factory=list, max_length=7)
    selections: dict[str, NamedSelection] = Field(min_length=1, max_length=200)
    cases: list[StructuralLoadCase] = Field(min_length=1, max_length=16)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def valid_project(self):
        import re

        if self.mesh_sha256 != case_digest(self.mesh):
            raise ValueError(
                "Project mesh changed; selections must be explicitly rebuilt for the new mesh."
            )
        if any(not re.fullmatch(NAME, n) or len(n) > 80 for n in self.selections):
            raise ValueError("Use unique identifier names for selections.")
        if sorted(e for b in self.bodies for e in b.elements) != list(
            range(len(self.mesh.tetrahedra))
        ):
            raise ValueError("Assign every element to exactly one project body.")
        if len(set(b.name for b in self.bodies)) != len(self.bodies):
            raise ValueError("Project body names must be unique.")
        if len(self.bodies) == 1 and self.bonds:
            raise ValueError("A single body cannot contain assembly bonds.")
        faces = dict(self.mesh.face_regions)
        for name, selection in self.selections.items():
            if any(n < 0 or n >= len(self.mesh.nodes) for n in selection.nodes):
                raise ValueError("Unknown node in named selection.")
            if selection.faces:
                faces[name] = selection.faces
        mesh = self.mesh.model_dump()
        mesh["face_regions"] = faces
        SolidMesh.model_validate(mesh)
        if len(set(c.name for c in self.cases)) != len(self.cases):
            raise ValueError("Load-case names must be unique.")
        if sum(len(c.factors) for c in self.cases) > 32:
            raise ValueError("At most 32 independent native solves per project run.")
        for case in self.cases:
            compile_case(self, case, case.factors[-1])
        return self

    def selection_nodes(self, name):
        if name not in self.selections:
            raise CaseError("Unknown named selection: " + name)
        selected = self.selections[name]
        if selected.nodes:
            return list(selected.nodes)
        from .solids import FACES

        return sorted(
            {
                self.mesh.tetrahedra[e][i]
                for e, f in selected.faces
                for i in FACES[f - 1]
            }
        )


def compile_case(project, case, factor=1.0):
    """Resolve named regions into one independently checked native request."""
    supports, prescribed, seen = [], [], set()
    for bc in case.boundaries:
        for n in project.selection_nodes(bc.selection):
            dofs = []
            for d, value in enumerate(bc.displacement_m, 1):
                if value is None:
                    continue
                if (n, d) in seen:
                    raise ValueError(
                        "Overlapping boundary assignments constrain the same node/DOF."
                    )
                seen.add((n, d))
                dofs.append(d)
                if value:
                    prescribed.append(
                        PrescribedDof(node=n, dof=d, value_m=value * factor)
                    )
            supports.append(SolidSupport(node=n, dofs=dofs))
    mesh = project.mesh.model_dump()
    forces, surface = [], []
    for load in case.loads:
        nodes = project.selection_nodes(load.selection)
        selection = project.selections[load.selection]
        vector = tuple(factor * v for v in load.total_force_n)
        if selection.faces:
            mesh["face_regions"][load.selection] = selection.faces
            surface.append(
                SolidSurfaceLoad(
                    region=load.selection,
                    total_force_n=vector,
                    pressure_pa=factor * load.pressure_pa,
                )
            )
        else:
            if load.pressure_pa:
                raise ValueError("Pressure requires an exterior-face selection.")
            forces.extend(
                SolidForce(node=n, force_n=tuple(v / len(nodes) for v in vector))
                for n in nodes
            )
    common = dict(
        name=f"{project.name}: {case.name}",
        mesh=SolidMesh.model_validate(mesh),
        supports=supports,
        forces=forces,
        surface_loads=surface,
    )
    if len(project.bodies) == 1:
        base = SolidCase(**common, material=project.bodies[0].material)
    else:
        base = BondedAssemblyCase(
            **common,
            bodies=project.bodies,
            bonds=project.bonds,
            timeout_s=project.timeout_s,
        )
    return DisplacementRequest(
        case=base, prescribed=prescribed, timeout_s=project.timeout_s
    )


def project_from_case(case):
    """Start a project from an existing checked-contract solid or assembly."""
    selections = {k: NamedSelection(faces=v) for k, v in case.mesh.face_regions.items()}
    boundaries, loads = [], []
    grouped = {}
    for s in case.supports:
        grouped.setdefault(tuple(sorted(s.dofs)), []).append(s.node)

    def name(prefix):
        i = 1
        while f"{prefix}_{i}" in selections:
            i += 1
        return f"{prefix}_{i}"

    for dofs, nodes in grouped.items():
        key = name("Support")
        selections[key] = NamedSelection(nodes=nodes)
        boundaries.append(
            BoundaryAssignment(
                name=key,
                selection=key,
                displacement_m=tuple(0.0 if d in dofs else None for d in (1, 2, 3)),
            )
        )
    for f in case.forces:
        if any(f.force_n):
            key = name("Load")
            selections[key] = NamedSelection(nodes=[f.node])
            loads.append(RegionLoad(selection=key, total_force_n=f.force_n))
    for load in case.surface_loads:
        if load.pressure_pa or any(load.total_force_n):
            loads.append(
                RegionLoad(
                    selection=load.region,
                    total_force_n=load.total_force_n,
                    pressure_pa=load.pressure_pa,
                )
            )
    bodies = (
        case.bodies
        if isinstance(case, BondedAssemblyCase)
        else [
            AssemblyBody(
                name="body",
                material=case.material,
                elements=list(range(len(case.mesh.tetrahedra))),
            )
        ]
    )
    return StructuralProject(
        name=case.name,
        mesh=case.mesh,
        mesh_sha256=case_digest(case.mesh),
        bodies=bodies,
        bonds=getattr(case, "bonds", []),
        selections=selections,
        cases=[StructuralLoadCase(name="Case_1", boundaries=boundaries, loads=loads)],
    )


def duplicate_case(project, index, name):
    data = project.model_dump()
    new = deepcopy(data["cases"][index])
    new["name"] = name
    data["cases"].append(new)
    return StructuralProject.model_validate(data)


def summarize_case(project, case, factor, loaded):
    result = loaded["result"]
    reaction = np.asarray(result["reaction_n"])
    boundaries = []
    for bc in case.boundaries:
        nodes = project.selection_nodes(bc.selection)
        vector = np.zeros(3)
        for d, v in enumerate(bc.displacement_m):
            if v is not None:
                vector[d] = reaction[nodes, d].sum()
        boundaries.append(
            dict(
                name=bc.name,
                selection=bc.selection,
                nodes=len(nodes),
                displacement_m=[
                    None if v is None else factor * v for v in bc.displacement_m
                ],
                reaction_n=vector.tolist(),
            )
        )
    return dict(
        case=case.name,
        factor=factor,
        boundaries=boundaries,
        max_displacement_m=float(
            np.max(np.linalg.norm(result["displacement_m"], axis=1))
        ),
        max_ip_von_mises_pa=float(np.max(result["ip_von_mises_pa"])),
        strain_energy_j=result["strain_energy_j"],
        applied_force_work_j=result["applied_force_work_j"],
        prescribed_reaction_work_j=result["prescribed_reaction_work_j"],
        checks=result["checks"],
        maximum_principal_strain=result["maximum_principal_strain"],
        passed=result["passed"],
    )
