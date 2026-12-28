"""Versioned linear planar frame and flat-shell contracts, with native MYSTRAN decks."""

from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record, Material, CaseError
from .beams import RectangularBeamSection
from .mesh import mesh_components, boundary_edges
from .mystran import _real


class StructuralSupport(Record):
    node: StrictInt = Field(ge=0)
    dofs: list[StrictInt] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def valid_dofs(self):
        if len(set(self.dofs)) != len(self.dofs) or not all(
            1 <= i <= 6 for i in self.dofs
        ):
            raise ValueError("Support DOFs must be unique integers 1–6.")
        return self


class StructuralLoad(Record):
    node: StrictInt = Field(ge=0)
    force_n: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0, 0, 0)
    moment_nm: tuple[FiniteFloat, FiniteFloat, FiniteFloat] = (0, 0, 0)


class FrameMember(Record):
    nodes: tuple[StrictInt, StrictInt]
    section: RectangularBeamSection = Field(default_factory=RectangularBeamSection)
    shear_factor: FiniteFloat = Field(default=0, ge=0, le=1)


class StructuralCase(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["frame2d", "flat_shell"] = "frame2d"
    units: Literal["SI"] = "SI"
    name: str = Field(default="Structural model", min_length=1, max_length=200)
    nodes: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=10000)
    members: list[FrameMember] = Field(default_factory=list, max_length=200)
    triangles: list[tuple[StrictInt, StrictInt, StrictInt]] = Field(
        default_factory=list, max_length=20000
    )
    thickness_m: FiniteFloat = Field(default=0.005, gt=0, le=10)
    material: Material = Field(
        default_factory=lambda: Material(young_modulus_pa=70e9, poisson_ratio=0.33)
    )
    supports: list[StructuralSupport] = Field(min_length=1)
    loads: list[StructuralLoad] = Field(default_factory=list)
    thermal_expansion_per_k: FiniteFloat = Field(default=0, ge=0, le=0.01)
    reference_temperature_k: FiniteFloat = Field(default=293.15, ge=0, le=10000)
    temperatures_k: list[FiniteFloat] | None = None

    @model_validator(mode="after")
    def valid_case(self):
        n = len(self.nodes)
        xy = np.asarray(self.nodes)
        if len(set(self.nodes)) != n or np.max(np.abs(xy)) > 1e6:
            raise ValueError(
                "Coordinates must be unique and within 1000 km of the origin."
            )
        if self.temperatures_k is not None and (
            self.kind != "frame2d"
            or len(self.temperatures_k) != n
            or any(t < 0 or t > 10000 for t in self.temperatures_k)
        ):
            raise ValueError(
                "Thermal nodal loads currently require a frame2d model with one Kelvin value per node."
            )
        if any(x.node >= n for x in [*self.supports, *self.loads]):
            raise ValueError("Unknown structural node ID.")
        if self.kind == "frame2d":
            if not self.members or self.triangles:
                raise ValueError("A frame needs members and cannot contain shells.")
            if any(any(d not in [1, 2, 6] for d in s.dofs) for s in self.supports):
                raise ValueError(
                    "Frame support DOFs are 1,2,6; 3,4,5 are suppressed automatically."
                )
            if any(
                l.force_n[2] or l.moment_nm[0] or l.moment_nm[1] for l in self.loads
            ):
                raise ValueError("Frame loads must lie in its XY plane.")
            adjacency = [set() for _ in range(n)]
            seen = set()
            for member in self.members:
                i, j = member.nodes
                if (
                    i == j
                    or min(i, j) < 0
                    or max(i, j) >= n
                    or tuple(sorted((i, j))) in seen
                ):
                    raise ValueError("Invalid or duplicate frame member.")
                seen.add(tuple(sorted((i, j))))
                if np.linalg.norm(xy[i] - xy[j]) < 1e-6:
                    raise ValueError(
                        "Frame members must be at least 1 micrometre long."
                    )
                adjacency[i].add(j)
                adjacency[j].add(i)
            if any(not a for a in adjacency):
                raise ValueError("Every frame node must belong to a member.")
            remaining = set(range(n))
            components = []
            while remaining:
                todo = [min(remaining)]
                component = set()
                while todo:
                    i = todo.pop()
                    if i in component:
                        continue
                    component.add(i)
                    todo.extend(adjacency[i] - component)
                remaining -= component
                components.append(sorted(component))
        else:
            if self.members or not self.triangles:
                raise ValueError(
                    "A flat shell needs triangles and cannot contain frame members."
                )
            _, components = mesh_components(self.nodes, self.triangles)
            boundary_edges(self.triangles)
            if any(6 in s.dofs for s in self.supports):
                raise ValueError("Flat shell drilling Rz is suppressed automatically.")
        for component in components:
            origin = xy[component].mean(axis=0)
            scale = max(float(np.ptp(xy[component], axis=0).max()), 1e-12)
            rows = []
            for s in self.supports:
                if s.node not in component:
                    continue
                x, y = (xy[s.node] - origin) / scale
                rigid = {
                    1: [1, 0, -y, 0, 0, 0],
                    2: [0, 1, x, 0, 0, 0],
                    6: [0, 0, 1, 0, 0, 0],
                    3: [0, 0, 0, 1, y, -x],
                    4: [0, 0, 0, 0, 1, 0],
                    5: [0, 0, 0, 0, 0, 1],
                }
                rows.extend(rigid[d] for d in s.dofs)
            dimensions = 3 if self.kind == "frame2d" else 6
            if (
                not rows
                or np.linalg.matrix_rank(np.array(rows)[:, :dimensions]) < dimensions
            ):
                raise ValueError(
                    "Every connected component must restrain its rigid-body modes."
                )
        return self


def validated_structure(case):
    return StructuralCase.model_validate(
        case.model_dump() if isinstance(case, StructuralCase) else case
    )


class BulkWriter:
    def __init__(self, header):
        self.lines = list(header)
        self.serial = 0

    def card(self, name, *fields):
        values = [str(v) for v in fields]
        if any(len(v) > 16 for v in values):
            raise CaseError("MYSTRAN field exceeds 16 columns.")
        count = max(2, (len(values) + 3) // 4)
        values += [""] * (count * 4 - len(values))
        labels = []
        for _ in range(count - 1):
            self.serial += 1
            labels.append(f"*{self.serial:07d}")
        for i in range(count):
            self.lines.append(
                f'{name+"*" if i==0 else labels[i-1]:<8}'
                + "".join(f"{v:>16}" for v in values[i * 4 : i * 4 + 4])
                + f'{labels[i] if i<count-1 else "":<8}'
            )

    def text(self):
        return "\n".join([*self.lines, "ENDDATA"]) + "\n"


def render_structural_deck(case):
    c = validated_structure(case)
    header = [
        "$ ANVIL linear planar structural model; SI m N Pa K",
        "SOL 1",
        "CEND",
        "TITLE = ANVIL structural model",
        "ECHO = NONE",
        "DISP(PRINT) = ALL",
        "SPCFORCE(PRINT) = ALL",
        "STRESS(PRINT,VONMISES) = ALL",
        "ELFORCE(PRINT,ENGR) = ALL",
    ]
    if c.kind == "flat_shell":
        header[-1] = "ELFORCE(PRINT,NODE) = ALL"
        header.append("STRAIN(PRINT,FIBER,VONMISES) = ALL")
    header += ["SPC = 1", "SUBCASE 1", " LOAD = 2"]
    if c.temperatures_k is not None:
        header.append(" TEMP(LOAD) = 5")
    header.append("BEGIN BULK")
    w = BulkWriter(header)
    for i, (x, y) in enumerate(c.nodes, 1):
        w.card("GRID", i, 0, _real(x), _real(y), "0.", 0)
    w.card(
        "MAT1",
        1,
        _real(c.material.young_modulus_pa),
        "",
        _real(c.material.poisson_ratio),
        "",
        _real(c.thermal_expansion_per_k),
        _real(c.reference_temperature_k),
    )
    if c.kind == "frame2d":
        for eid, m in enumerate(c.members, 1):
            a, b = np.asarray(c.nodes)[list(m.nodes)]
            dx, dy = b - a
            length = float(np.linalg.norm(b - a))
            sec = m.section
            h, z = sec.height_m / 2, sec.width_m / 2
            w.card(
                "CBAR",
                eid,
                eid,
                m.nodes[0] + 1,
                m.nodes[1] + 1,
                _real(-dy / length),
                _real(dx / length),
                "0.",
            )
            w.card(
                "PBAR",
                eid,
                1,
                _real(sec.area_m2),
                _real(sec.bending_inertia_m4),
                _real(sec.out_of_plane_inertia_m4),
                "0.",
                "0.",
                "",
                *[_real(v) for v in [h, z, h, -z, -h, -z, -h, z]],
                _real(m.shear_factor),
                _real(m.shear_factor),
                "0.",
            )
    else:
        w.card("PARAM", "ELFORCEN", "BASIC")
        w.card("PSHELL", 1, 1, _real(c.thickness_m), 1, "", 1)
        for eid, tri in enumerate(c.triangles, 1):
            w.card("CTRIA3", eid, 1, *(v + 1 for v in tri))
    fixed = [set("345") if c.kind == "frame2d" else set("6") for _ in c.nodes]
    for s in c.supports:
        fixed[s.node].update(str(d) for d in s.dofs)
    for i, dofs in enumerate(fixed, 1):
        if dofs:
            w.card("SPC", 1, i, "".join(sorted(dofs)), "0.")
    for load in c.loads:
        for name, values in [("FORCE", load.force_n), ("MOMENT", load.moment_nm)]:
            for axis, value in enumerate(values):
                if value:
                    direction = ["0."] * 3
                    direction[axis] = "1."
                    w.card(name, 2, load.node + 1, 0, _real(value), *direction)
    if not any(any(l.force_n) or any(l.moment_nm) for l in c.loads):
        w.card("FORCE", 2, 1, 0, "0.", "1.", "0.", "0.")
    if c.temperatures_k is not None:
        for i, t in enumerate(c.temperatures_k, 1):
            w.card("TEMP", 5, i, _real(t))
    return w.text()
