"""Conforming, perfectly bonded C3D10 bodies with explicit material ownership.

Shared interface nodes enforce continuity. Every cross-body face must be named
as a bond; a coincident/nearby surface is never silently treated as bonded.
"""

from itertools import combinations
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator, model_serializer
from .models import Record, Material
from .solids import SolidMesh, SolidCase, SolidSupport, SolidForce, SolidSurfaceLoad, FACES


class AssemblyBody(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    material: Material
    elements: list[StrictInt] = Field(min_length=1, max_length=12000)


class BondedInterface(Record):
    name: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    body_a: str
    body_b: str
    kind: Literal["shared_nodes"] = "shared_nodes"


class BodyAcceleration(Record):
    """SI mass properties used to partition consistent loads on shared nodes."""
    density_kg_m3: dict[str, FiniteFloat]
    gravity_m_s2: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0., 0., 0.)
    frame_m_s2: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0., 0., 0.)

    def contributions(self, case):
        from .load_study import mass_weights

        if set(self.density_kg_m3) != {b.name for b in case.bodies}:
            raise ValueError("Assign density to each named body exactly once.")
        acceleration = np.subtract(self.gravity_m_s2, self.frame_m_s2)
        rows = []
        for body in case.bodies:
            cells = [case.mesh.tetrahedra[e] for e in body.elements]
            subset = case.mesh.model_copy(update={"tetrahedra": cells})
            weights = mass_weights(subset, self.density_kg_m3[body.name])
            rows.append(weights[:, None]*acceleration)
        return np.asarray(rows)


class BondedAssemblyCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["bonded_assembly"] = "bonded_assembly"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Bonded solid assembly", min_length=1, max_length=200)
    mesh: SolidMesh
    bodies: list[AssemblyBody] = Field(min_length=2, max_length=8)
    bonds: list[BondedInterface] = Field(min_length=1, max_length=7)
    supports: list[SolidSupport] = Field(min_length=1)
    forces: list[SolidForce] = Field(default_factory=list)
    surface_loads: list[SolidSurfaceLoad] = Field(default_factory=list)
    timeout_s: FiniteFloat = Field(default=120, gt=0, le=3600)
    body_acceleration: BodyAcceleration | None = None

    @model_serializer(mode="wrap")
    def serialize_case(self, handler):
        # Preserve the exact request digests of earlier assembly archives.
        data = handler(self)
        if self.body_acceleration is None:
            data.pop("body_acceleration", None)
        return data

    @classmethod
    def validated(cls, value):
        return cls.model_validate(value.model_dump() if isinstance(value, cls) else value)

    def mechanical_case(self):
        # Single-material surrogate is used only for geometry/load/support
        # validation and common deck scaffolding, never for assembly stresses.
        return SolidCase(name=self.name, mesh=self.mesh, material=self.bodies[0].material,
                         supports=self.supports, forces=self.forces, surface_loads=self.surface_loads)

    @model_validator(mode="after")
    def valid_assembly(self):
        names = [b.name for b in self.bodies]
        if len(set(names)) != len(names):
            raise ValueError("Assembly body names must be unique.")
        elements = [e for b in self.bodies for e in b.elements]
        if sorted(elements) != list(range(len(self.mesh.tetrahedra))):
            raise ValueError("Assign every assembly element to exactly one body.")
        if any(b.material.poisson_ratio > .49 for b in self.bodies):
            raise ValueError("Assembly materials require nu <= 0.49.")
        self.mechanical_case()
        topology = assembly_topology(self)
        interface_nodes = set()
        for bond in topology["bonds"]:
            nodes = set(bond["nodes"])
            if nodes & interface_nodes:
                raise ValueError("Intersecting bonded interfaces/junctions are outside this release.")
            interface_nodes |= nodes
        if any(s.node in interface_nodes for s in self.supports):
            raise ValueError("Supports on bonded interface nodes are not supported.")
        if self.body_acceleration is not None:
            if self.kind != "bonded_assembly":
                raise ValueError("Distributed acceleration requires a static bonded assembly.")
            expected = self.body_acceleration.contributions(self).sum(axis=0)
            actual = np.zeros_like(expected)
            for force in self.forces:
                actual[force.node] += force.force_n
            ids = sorted(interface_nodes)
            if not np.array_equal(actual[ids], expected[ids]):
                raise ValueError("Only the exact mass contributions may load shared interface nodes.")
        elif any(f.node in interface_nodes for f in self.forces):
            raise ValueError("Nodal loads on bonded interfaces are not supported.")
        t = np.asarray(self.mesh.tetrahedra)
        for load in self.surface_loads:
            for e, f in self.mesh.face_regions[load.region]:
                if set(t[e, list(FACES[f-1])]) & interface_nodes:
                    raise ValueError("Loaded surfaces must not touch a bonded interface.")
        return self


def assembly_topology(case):
    """Derive face ownership, connected body regions and declared interfaces."""
    t = np.asarray(case.mesh.tetrahedra)
    owners = np.empty(len(t), dtype=int)
    for i, body in enumerate(case.bodies):
        owners[body.elements] = i
    faces = {}
    neighbours = [set() for _ in t]
    shared = {}
    for e, row in enumerate(t):
        for f, local in enumerate(FACES, 1):
            faces.setdefault(tuple(sorted(row[list(local[:3])])), []).append((e, f))
    for pairs in faces.values():
        if len(pairs) != 2:
            continue
        (ea, fa), (eb, fb) = pairs
        if owners[ea] == owners[eb]:
            neighbours[ea].add(eb)
            neighbours[eb].add(ea)
        else:
            key = tuple(sorted((int(owners[ea]), int(owners[eb]))))
            shared.setdefault(key, []).append(((ea, fa), (eb, fb)))
    for body in case.bodies:
        seen, todo = {body.elements[0]}, [body.elements[0]]
        while todo:
            for e in neighbours[todo.pop()] - seen:
                seen.add(e)
                todo.append(e)
        if seen != set(body.elements):
            raise ValueError("Each named body must be connected through complete faces.")
    names = {b.name: i for i, b in enumerate(case.bodies)}
    declared, bond_names, result = set(), set(), []
    for bond in case.bonds:
        if bond.name in bond_names or bond.body_a not in names or bond.body_b not in names or bond.body_a == bond.body_b:
            raise ValueError("Bonds require unique names and two distinct existing bodies.")
        bond_names.add(bond.name)
        a, b = names[bond.body_a], names[bond.body_b]
        key = tuple(sorted((a, b)))
        if key in declared or key not in shared:
            raise ValueError("Each bond must identify one unique shared-face body pair.")
        declared.add(key)
        pairs = [pair if owners[pair[0][0]] == a else pair[::-1] for pair in shared[key]]
        nodes = sorted({int(n) for (e, f), _ in pairs for n in t[e, list(FACES[f-1])]})
        result.append(dict(name=bond.name, body_a=bond.body_a, body_b=bond.body_b,
                           body_a_index=a, body_b_index=b, face_pairs=pairs, nodes=nodes))
    if declared != shared.keys():
        raise ValueError("Every shared face between different bodies needs an explicit bond.")
    body_nodes = [set(t[b.elements].ravel().tolist()) for b in case.bodies]
    for a, b in combinations(range(len(case.bodies)), 2):
        expected = {n for bond in result if {bond["body_a_index"], bond["body_b_index"]} == {a, b}
                    for n in bond["nodes"]}
        if body_nodes[a] & body_nodes[b] != expected:
            raise ValueError("Bodies may share nodes only through their declared bonded faces.")
    return dict(owners=owners, bonds=result, body_nodes=body_nodes)


def render_assembly_deck(case):
    from .calculix import render_solid_deck

    c = BondedAssemblyCase.validated(case)
    deck = render_solid_deck(c.mechanical_case())
    helix = c.mesh.provenance.get("helix")
    if isinstance(helix, dict) and helix.get("linear_solver") == "spooles":
        # Thin swept panels can exhaust mixed-precision iterative refinement
        # in the Windows 2.23 PaStiX build. Keep every equilibrium check.
        deck = deck.replace("*STATIC\n", "*STATIC,SOLVER=SPOOLES\n", 1)
    start, end = deck.index("*MATERIAL, NAME=ISOTROPIC"), deck.index("*BOUNDARY")
    lines = []
    for i, body in enumerate(c.bodies, 1):
        lines.append(f"*ELSET, ELSET=BODY_{i}")
        ids = [str(e+1) for e in body.elements]
        lines.extend(", ".join(ids[j:j+16]) for j in range(0, len(ids), 16))
        lines.extend([f"*MATERIAL, NAME=MATERIAL_{i}", "*ELASTIC",
                      f"{body.material.young_modulus_pa:.12e}, {body.material.poisson_ratio:.12e}",
                      f"*SOLID SECTION, ELSET=BODY_{i}, MATERIAL=MATERIAL_{i}"])
    return deck[:start] + "\n".join(lines) + "\n" + deck[end:]


def solve_assembly(case, root="runs", *, executable=None, cancel_event=None):
    from .calculix import _solve_static
    from .assembly_results import assembly_result

    c = BondedAssemblyCase.validated(case)
    return _solve_static(c, root, deck=render_assembly_deck(c), check_result=assembly_result,
                         kind="bonded_assembly_run", prefix="assembly", executable=executable,
                         timeout_s=c.timeout_s, cancel_event=cancel_event)


def export_assembly_input(case, root="runs"):
    from .engineering_runs import new_run, seal_run
    from .io import case_digest

    c = BondedAssemblyCase.validated(case)
    folder = new_run(c, root, "assembly-input")
    (folder / "model.inp").write_text(render_assembly_deck(c), encoding="ascii", newline="\n")
    seal_run(folder, dict(kind="bonded_assembly_input", status="export_only", passed=False,
                          request_sha256=case_digest(c), native_solver_executed=False))
    return folder
