"""Bounded frictionless planar contact between two independently meshed blocks.

032 qualifies zero-Poisson contact; 033 adds equal-modulus lateral Poisson response.
Both qualify axial motion, linear elasticity and planar interfaces.
The finite penalty stiffness is part of the model, with units Pa/m.
"""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, CaseError
from .solids import SolidGeometry, SolidMesh, EDGES
from .mesh_refinement import RefinedBoxGeometry, face_spacing


class ContactRecipe(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["planar_contact"] = "planar_contact"
    left_length_m: FiniteFloat = Field(default=0.04, ge=0.001, le=1)
    right_length_m: FiniteFloat = Field(default=0.04, ge=0.001, le=1)
    width_m: FiniteFloat = Field(default=0.02, ge=0.001, le=1)
    height_m: FiniteFloat = Field(default=0.02, ge=0.001, le=1)
    left_mesh_size_m: FiniteFloat = Field(default=0.012, ge=1e-5, le=1)
    right_mesh_size_m: FiniteFloat = Field(default=0.009, ge=1e-5, le=1)
    interface_size_m: FiniteFloat | None = Field(default=None, ge=1e-5, le=1)
    left_young_pa: FiniteFloat = Field(default=70e9, ge=1e6, le=1e12)
    right_young_pa: FiniteFloat = Field(default=210e9, ge=1e6, le=1e12)
    poisson_ratio: FiniteFloat = Field(default=0.0, ge=0.0, le=0.35)
    initial_gap_m: FiniteFloat = Field(default=1e-5, ge=0)
    # Positive approach moves the right end in -X. Each target is a new static step.
    approach_targets_m: list[FiniteFloat] = Field(
        default_factory=lambda: [1.5e-5, 0.0], min_length=1, max_length=4
    )
    penalty_pa_per_m: FiniteFloat = Field(default=1e15, ge=1e6, le=1e18)
    timeout_s: FiniteFloat = Field(default=300, gt=0, le=3600)

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def bounded(self):
        if self.poisson_ratio and self.left_young_pa != self.right_young_pa:
            raise ValueError(
                "Nonzero Poisson contact requires equal Young moduli for the qualified uniform lateral-expansion case."
            )
        length = min(
            self.left_length_m, self.right_length_m, self.width_m, self.height_m
        )
        if (
            self.initial_gap_m > 0.001 * length
            or max(map(abs, self.approach_targets_m)) > 0.002 * length
        ):
            raise ValueError(
                "Gap <= 0.1% and approach <= 0.2% of the smallest dimension are supported."
            )
        compliance = (
            self.left_length_m / self.left_young_pa
            + self.right_length_m / self.right_young_pa
        )
        if not 10 <= self.penalty_pa_per_m * compliance <= 1e5:
            raise ValueError(
                "Require penalty times axial compliance between 10 and 100000."
            )
        if not any(self.approach_targets_m):
            raise ValueError("At least one approach target must be nonzero.")
        for i in range(2):
            g = self.geometry(i)
            if g.length_m * g.width_m * g.height_m / g.mesh_size_m**3 > 250:
                raise ValueError(
                    "Contact mesh preparation budget exceeded; increase mesh size."
                )
        return self

    def geometry(self, body):
        g = SolidGeometry(
            length_m=[self.left_length_m, self.right_length_m][body],
            width_m=self.width_m,
            height_m=self.height_m,
            mesh_size_m=[self.left_mesh_size_m, self.right_mesh_size_m][body],
        )
        if self.interface_size_m is not None:
            return RefinedBoxGeometry(
                **g.model_dump(),
                region=["xmax", "xmin"][body],
                fine_size_m=self.interface_size_m,
                transition_m=min(g.length_m, 3 * self.interface_size_m),
            )
        return g

    def approach(self, time):
        step = min(int(np.ceil(time)), len(self.approach_targets_m))
        previous = self.approach_targets_m[step - 2] if step > 1 else 0.0
        return previous + (time - (step - 1)) * (
            self.approach_targets_m[step - 1] - previous
        )

    def reference(self, approach):
        area = self.width_m * self.height_m
        compliance = (
            self.left_length_m / self.left_young_pa
            + self.right_length_m / self.right_young_pa
        )
        pressure = max(approach - self.initial_gap_m, 0) / (
            compliance + 1 / self.penalty_pa_per_m
        )
        penetration = pressure / self.penalty_pa_per_m
        return dict(
            pressure_pa=pressure,
            force_n=area * pressure,
            signed_gap_m=max(self.initial_gap_m - approach, 0) - penetration,
            strain_energy_j=0.5 * area * pressure**2 * compliance,
            penalty_energy_j=0.5 * area * pressure * penetration,
        )

    def schedule(self):
        previous = 0.0
        values = []
        for target in self.approach_targets_m:
            values.extend(previous + (target - previous) * i / 10 for i in range(1, 11))
            previous = target
        return values


class ContactRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["planar_contact_mesh"] = "planar_contact_mesh"
    recipe: ContactRecipe
    left: SolidMesh
    right: SolidMesh

    @classmethod
    def validated(cls, value):
        return cls.model_validate(
            value.model_dump() if isinstance(value, cls) else value
        )

    @model_validator(mode="after")
    def valid_pair(self):
        if sum(len(m.tetrahedra) for m in (self.left, self.right)) > 2000:
            raise ValueError("Contact supports at most 2000 combined C3D10 elements.")
        for b, mesh in enumerate((self.left, self.right)):
            g = self.recipe.geometry(b)
            face_spacing(mesh, g)
            x, cells = np.asarray(mesh.nodes), np.asarray(mesh.tetrahedra)
            # Straight sided elements only. All geometric contact faces stay planar.
            for k, (i, j) in enumerate(EDGES, 4):
                if not np.allclose(
                    x[cells[:, k]],
                    (x[cells[:, i]] + x[cells[:, j]]) / 2,
                    atol=1e-10 * max(g.length_m, g.width_m, g.height_m),
                    rtol=0,
                ):
                    raise ValueError("Contact requires straight-sided C3D10 meshes.")
        return self

    def arrays(self):
        right = np.asarray(self.right.nodes).copy()
        right[:, 0] += self.recipe.left_length_m + self.recipe.initial_gap_m
        return (
            np.vstack((self.left.nodes, right)),
            np.vstack(
                (
                    self.left.tetrahedra,
                    np.asarray(self.right.tetrahedra) + len(self.left.nodes),
                )
            ),
        )

    def boundaries(self):
        fixed = np.zeros((len(self.left.nodes) + len(self.right.nodes), 3), bool)
        offset = 0
        for b, m in enumerate((self.left, self.right)):
            for region, dof in [(["xmin", "xmax"][b], 0), ("ymin", 1), ("zmin", 2)]:
                fixed[np.asarray(m.region_nodes(region)) + offset, dof] = True
            offset += len(m.nodes)
        return fixed


def render_contact_deck(request):
    r = ContactRequest.validated(request)
    x, cells = r.arrays()
    lines = ["*HEADING", "ANVIL 032 planar frictionless contact - m N Pa", "*NODE"]
    lines += [
        f"{i + 1}, " + ", ".join(f"{v:.12e}" for v in row) for i, row in enumerate(x)
    ]
    eo = 0
    for b, mesh in enumerate((r.left, r.right)):
        lines += [f"*ELEMENT,TYPE=C3D10,ELSET=B{b}"]
        for e in range(eo, eo + len(mesh.tetrahedra)):
            lines.append(f"{e + 1}, " + ", ".join(str(n + 1) for n in cells[e]))
        lines += [
            f"*MATERIAL,NAME=M{b}",
            "*ELASTIC",
            f"{[r.recipe.left_young_pa, r.recipe.right_young_pa][b]:.12e},"
            + (f"{r.recipe.poisson_ratio:.12e}" if r.recipe.poisson_ratio else "0"),
            f"*SOLID SECTION,ELSET=B{b},MATERIAL=M{b}",
            "*SURFACE,TYPE=ELEMENT,NAME=" + ["MASTER", "SLAVE"][b],
        ]
        lines += [
            f"{eo + e + 1},S{f}" for e, f in mesh.face_regions[["xmax", "xmin"][b]]
        ]
        eo += len(mesh.tetrahedra)
    lines += [
        "*NSET,NSET=ALLN,GENERATE",
        f"1,{len(x)},1",
        "*ELSET,ELSET=ALLE,GENERATE",
        f"1,{len(cells)},1",
        "*SURFACE INTERACTION,NAME=CONTACT",
        "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
        f"{r.recipe.penalty_pa_per_m:.12e},1",
        "*CONTACT PAIR,INTERACTION=CONTACT,TYPE=SURFACE TO SURFACE",
        "SLAVE,MASTER",
        "*BOUNDARY",
    ]
    lines += [f"{n + 1},{d + 1},{d + 1},0" for n, d in zip(*np.where(r.boundaries()))]
    for target in r.recipe.schedule():
        lines += [
            "*STEP,INC=100",
            "*STATIC",
            "1,1,1e-6,1",
            "*CONTROLS,PARAMETERS=FIELD",
            "1e-8,1e-8,,,1e-8,,1e-8",
            "*CONTROLS,PARAMETERS=CONTACT",
            "0,0,1,100",
            "*BOUNDARY",
        ]
        lines += [
            f"{len(r.left.nodes) + n + 1},1,1,{-target:.12e}"
            for n in r.right.region_nodes("xmax")
        ]
        lines += [
            "*NODE PRINT,NSET=ALLN,FREQUENCY=1",
            "U,RF",
            "*EL PRINT,ELSET=ALLE,FREQUENCY=1",
            "S,E,ENER",
            "*CONTACT PRINT,SLAVE=SLAVE,MASTER=MASTER,FREQUENCY=1",
            "CDIS,CSTR,CELS,CF,CNUM",
            "*END STEP",
        ]
    return "\n".join(lines) + "\n"


def prepare_contact(recipe, root="runs", *, cancel_event=None):
    from .solid_meshing import mesh_solid
    from .beam_archives import _bytes

    p = ContactRecipe.validated(recipe)
    meshes = []
    for b in range(2):
        if cancel_event is not None and cancel_event.is_set():
            raise CaseError("Contact preparation cancelled.")
        path = mesh_solid(
            p.geometry(b), root, timeout_s=p.timeout_s, cancel_event=cancel_event
        )
        meshes.append(SolidMesh.model_validate_json(_bytes(path / "mesh.json")))
    return ContactRequest(recipe=p, left=meshes[0], right=meshes[1])
