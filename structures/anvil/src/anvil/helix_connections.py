"""Read a HELIX connection study from the exact STEP and build an ANVIL panel."""
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
import re
from typing import Literal

from pydantic import Field, FiniteFloat, StrictBool, StrictInt, model_validator

from .airframe_load_path import PathLoads
from .airframe_path_mesh import Vector, WingPanel, panel_assembly
from .assemblies import BodyAcceleration
from .beam_archives import _bytes
from .component_materials import assign_assembly
from .models import Record


class Card(Record):
    name: str = Field(min_length=1, max_length=80)
    E_GPa: FiniteFloat = Field(gt=0, le=10000.)
    nu: FiniteFloat = Field(gt=-1, le=.49)
    density_kg_m3: FiniteFloat = Field(gt=0, le=100000.)


class Loading(Record):
    name: str = Field(min_length=1, max_length=80)
    wing: Literal["Wing.Right", "Wing.Left"]
    rib: StrictInt = Field(ge=1, le=16)
    upper_pa: FiniteFloat
    lower_pa: FiniteFloat
    fitting_mm: FiniteFloat = Field(gt=0, le=5000.)
    gravity: Vector
    acceleration: Vector
    rigid: StrictBool


class Panel(Record):
    root_m: Vector
    tip_m: Vector
    chord_m: FiniteFloat
    tip_chord_m: FiniteFloat
    web_m: FiniteFloat
    skin_m: FiniteFloat
    clear_height_m: FiniteFloat
    fitting_length_m: FiniteFloat
    rib_fraction: FiniteFloat = Field(gt=0, lt=1)
    rib_width_m: FiniteFloat = Field(gt=0)


class Study(Record):
    case: Loading
    panel: Panel
    sources: dict[str, str]
    materials: dict[str, Card]

    @model_validator(mode="after")
    def check(self):
        wing = self.case.wing
        rib = f"{wing}.Rib.{self.case.rib:02d}"
        expected = dict(upper_skin=wing+".Skin", lower_skin=wing+".Skin",
                        main_spar=wing+".Web", root_fitting="Fuselage.Skin",
                        fore_rib=rib+".Fore", aft_rib=rib+".Aft")
        if self.sources != expected or set(self.materials) != set(expected):
            raise ValueError("HELIX case does not identify all six panel parts.")
        if (self.materials["upper_skin"] != self.materials["lower_skin"]
                or self.panel.fitting_length_m != self.case.fitting_mm/1000):
            raise ValueError("Inconsistent skin material or fitting length.")
        if not (self.case.upper_pa or self.case.lower_pa):
            raise ValueError("Specify at least one nonzero wall pressure.")
        return self


class Channel(Record):
    key: str = Field(pattern=r"^Spar_[0-9]+_(Right|Left|Through)$")
    start_m: Vector
    end_m: Vector
    radius_m: FiniteFloat = Field(gt=0, le=1.)
    stock: StrictBool


class Transfer(Record):
    installation_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    version: Literal[1]
    design_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    plan_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    bodies: list[str] = Field(min_length=1, max_length=256)
    channels: list[Channel] = Field(max_length=128)
    studies: list[Study] = Field(max_length=32)

    @model_validator(mode="after")
    def check(self):
        names = {name.replace(".", "_") for name in self.bodies}
        if (len(self.bodies) != len(names) or
                any(not re.fullmatch("[A-Za-z][A-Za-z0-9_.-]{0,95}", key) for key in self.bodies)):
            raise ValueError("Ambiguous HELIX part names.")
        if any((c.key in names) != c.stock for c in self.channels):
            raise ValueError("Spar stock and channel list disagree.")
        if len({s.case.name.strip().casefold() for s in self.studies}) != len(self.studies):
            raise ValueError("Duplicate HELIX load case name.")
        if any(not set(s.sources.values()) <= set(self.bodies) for s in self.studies):
            raise ValueError("HELIX load case points to a missing body.")
        return self


def decode(raw):
    head, _, rest = raw.partition(b"\n")
    line, _, step = rest.partition(b"\n")
    if (head.strip() != b"ISO-10303-21;" or len(line) > 262260 or
            not line.startswith(b"/*HELIX-CONNECTIONS-1 ") or not line.endswith(b"*/")):
        raise ValueError("Select a structural STEP exported with a HELIX connection plan.")
    _, checksum, data = line[:-2].split(b" ", 2)
    payload = b64decode(data, validate=True)
    if sha256(head+b"\n"+step+payload).hexdigest().encode("ascii") != checksum:
        raise ValueError("HELIX STEP or its connection study has changed. Export the kit again.")
    return Transfer.model_validate_json(payload, strict=True)


def identify(raw, bodies):
    """Match exact assembly labels, never positional order or nearest centroids."""
    packet = decode(raw)
    labels = [b["name"].split("/")[-1] for b in bodies]
    if len(labels) != len(packet.bodies) or set(labels) != set(packet.bodies):
        raise ValueError("Imported structural bodies do not match the HELIX assembly labels.")
    for body, name in zip(bodies, labels):
        body.update(name=name, component=name.replace(".", "_"))
    return [c.model_dump(mode="json") for c in packet.channels]


def inspect(path):
    raw = _bytes(Path(path), 64*1024**2)
    data = decode(raw)
    if not data.studies:
        raise ValueError("Add a wing case in HELIX Connections, then export the STEP again.")
    return sha256(raw).hexdigest(), data


def inputs(path, pin, index, links=None):
    identity, packet = inspect(path)
    if identity != pin or type(index) is not int or not 0 <= index < len(packet.studies):
        raise ValueError("The selected HELIX file or case changed. Select it again.")
    study = packet.studies[index]
    case, panel = study.case, study.panel
    recipe = WingPanel(**panel.model_dump(exclude={"rib_width_m", "rib_fraction"}),
                       datum_sha256=identity, half_chord_cells=4)
    base = panel_assembly(recipe, rib=dict(fraction=panel.rib_fraction, width_m=panel.rib_width_m))
    cards = {name: dict(name=c.name, E=c.E_GPa*1.e9, nu=c.nu, density=c.density_kg_m3)
             for name, c in study.materials.items()}
    if links is not None:
        matched = {k: links[src.replace(".", "_")] for k, src in study.sources.items()
                   if src.replace(".", "_") in links}
        if not matched:
            raise ValueError("No matching FOUNDRY pins for the selected HELIX parts.")
        cards.update(matched)
    base = assign_assembly(base, cards)
    base.name = f"{case.wing} / {case.name}"
    # Propagate the printed E13.6 intervals through the strain gradients
    # of thin cells and retain the raw discrepancy for review.
    base.mesh.provenance["displacement_verification"] = "calculix-dat-rounding-intervals"
    base.mesh.provenance["helix"] = dict(linear_solver="spooles", step_sha256=identity, plan_sha256=packet.plan_sha256,
        design_sha256=packet.design_sha256, sources=study.sources, case=case.model_dump(mode="json"),
        foundry_overrides=sorted(matched) if links is not None else [])
    acc = None
    if any(case.gravity) or any(case.acceleration):
        acc = BodyAcceleration(density_kg_m3={k: c["density"] for k, c in cards.items()},
                               gravity_m_s2=case.gravity, frame_m_s2=case.acceleration)
    dual = bool(case.upper_pa and case.lower_pa)
    return base, PathLoads(region="upper_wall" if case.upper_pa else "lower_wall",
        pressure_pa=case.upper_pa or case.lower_pa, second_region="lower_wall" if dual else None,
        second_pressure_pa=case.lower_pa if dual else None, acceleration=acc)
