"""Read a HELIX STEP kit with the installation record pinned inside the STEP."""
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .beam_archives import _bytes
from .fitted_equipment import Review, inventory
from .fitted_interfaces import JointReview
from .fitted_conditions import Event
from .fitted_adaptive import Focus
from .helix_connections import Card, decode
from .models import Record
from .surface_masks import Footprint, check_regions

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Seat(Record):
    a: str
    b: str
    total_n_m: FiniteFloat = Field(gt=0, le=1.e13)
    search_mm: FiniteFloat = Field(gt=0, le=50)


class Clamp(Record):
    part: str
    centre_mm: Vector | None = None
    radius_mm: FiniteFloat | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def patch(self):
        if (self.centre_mm is None) != (self.radius_mm is None):
            raise ValueError("Supply both the support centre and radius or neither.")
        return self


class Flight(Record):
    footprints: dict[str, Footprint] = Field(default_factory=dict, max_length=8)
    markers: list[str] = Field(min_length=1, max_length=8)
    reference_pa: FiniteFloat = Field(ge=0.)
    max_gap_mm: FiniteFloat = Field(default=.5, gt=0., le=20.)
    minimum_cosine: FiniteFloat = Field(default=.5, ge=.1, le=1.)
    targets: list[str] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def selections(self):
        check_regions(self.footprints, self.markers)
        for group in (self.markers, self.targets):
            if len(set(group)) != len(group) or any(not s.strip() or len(s) > 128 for s in group):
                raise ValueError("Use distinct marker and target names.")
        return self


class Refinement(Record):
    root_mm: FiniteFloat | None = Field(default=None, ge=.2, le=100.)
    root_radius_mm: FiniteFloat = Field(default=10., gt=0., le=200.)
    bore_mm: FiniteFloat | None = Field(default=None, ge=.2, le=100.)
    bore_radius_mm: FiniteFloat = Field(default=4., gt=0., le=100.)

    @model_validator(mode="after")
    def sizes(self):
        if self.root_mm is None and self.bore_mm is None:
            raise ValueError("Select a root or bore target.")
        for target, radius in ((self.root_mm, self.root_radius_mm), (self.bore_mm, self.bore_radius_mm)):
            if target is not None and target > radius:
                raise ValueError("Local radius must cover at least one target edge.")
        return self


class SkinProbe(Record):
    part: str = Field(min_length=1)
    start_mm: Vector
    end_mm: Vector
    radius_mm: FiniteFloat = Field(default=4., gt=0., le=100.)
    intervals: int = Field(default=3, ge=2, le=8, strict=True)


class FacePatch(Record):
    centre_mm: Vector
    normal_a: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
    rectangle_mm: tuple[FiniteFloat, FiniteFloat] | None = None
    radii_mm: tuple[FiniteFloat, FiniteFloat] | None = None
    divisions: int = Field(strict=True, default=12, ge=3, le=48)

    @model_validator(mode="after")
    def dimensions(self):
        if bool(self.rectangle_mm) == bool(self.radii_mm):
            raise ValueError("Choose a rectangle or annular seat.")
        if self.rectangle_mm and min(self.rectangle_mm) <= 0:
            raise ValueError("Both face dimensions must be positive.")
        if self.radii_mm and not 0 <= self.radii_mm[0] < self.radii_mm[1]:
            raise ValueError("Invalid inner and outer seat radii.")
        return self


class Setup(Record):
    face_patches: dict[str, FacePatch] = Field(default_factory=dict, max_length=16)
    interfaces: JointReview | None = None
    case_name: str = Field(default="", max_length=80, pattern=r"^[^\x00-\x1f\x7f]*$")
    skin_probe: SkinProbe | None = None
    focus: Focus | None = None
    element_type: Literal["C3D4", "C3D10"] = "C3D4"
    refinement: Refinement | None = None
    distributed_bearing: bool = False
    distributed_bond: bool = False
    flight: Flight | None = None
    size_mm: FiniteFloat = Field(default=14., ge=.2, le=200.)
    supports: list[Clamp] = Field(max_length=32)
    free_flight: bool = Field(default=False, strict=True)
    resolve_supports: bool = Field(default=False, strict=True)
    events: list[Event] = Field(default_factory=list, max_length=64)
    gravity: Vector = (0., 0., -9.80665)
    frame: Vector = (0., 0., 0.)
    origin_m: Vector = (0., 0., 0.)
    equipment: Review | None = None
    forces_n: dict[str, Vector] = Field(default_factory=dict)
    overrides: dict[str, Card] = Field(default_factory=dict)
    card_evidence: dict[str, dict] = Field(default_factory=dict, max_length=128)
    seats: list[Seat] = Field(default_factory=list, max_length=512)
    bond_modulus_pa: FiniteFloat = Field(default=1.e8, gt=0, le=1.e12)
    fastener_n_m: FiniteFloat = Field(default=1.e7, gt=0, le=1.e13)
    reviewed_step_sha256: str = Field(pattern="^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def local_targets(self):
        if self.face_patches and (self.distributed_bond or
                                  self.distributed_bearing and any(p.radii_mm for p in self.face_patches.values()) or
                                  self.interfaces and self.interfaces.root_spread_mm):
            raise ValueError("Select finite faces separately from alternate transfer models.")
        if self.resolve_supports and self.free_flight:
            raise ValueError("Free flight cannot report physical support reactions.")
        if self.free_flight == bool(self.supports):
            raise ValueError("Choose physical supports or free flight exclusively.")
        if self.free_flight and any(self.frame):
            raise ValueError("Set frame acceleration to zero before using inertia relief.")
        if self.interfaces and self.interfaces.preload_n is not None and not self.distributed_bearing:
            raise ValueError("Enable distributed bearing to screen fastener preload.")
        r = self.refinement
        if r and any(h is not None and h >= self.size_mm for h in (r.root_mm, r.bore_mm)):
            raise ValueError("Local targets must be smaller than the global target.")
        return self


def digest(obj):
    return sha256(json.dumps(obj, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def read_kit(folder, destination=None):
    root = Path(folder)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Select the HELIX STEP kit directory.")
    written = 0

    def read(name, expected=None, mb=32):
        nonlocal written
        raw = _bytes(root/name, mb*1024**2)
        written += len(raw)
        if written > 300*1024**2:
            raise ValueError("The structural inputs exceed 300 MiB.")
        if expected is not None and sha256(raw).hexdigest() != expected:
            raise ValueError(f"{name} changed. Export the complete kit again.")
        if destination is not None:
            with (destination/name).open("xb") as f:
                f.write(raw)
        return raw

    manifest = json.loads(read("structure.json", mb=64))
    if (manifest.get("format"), manifest.get("version"), manifest.get("units")) != ("helix-structure", 1, "mm"):
        raise ValueError("Select a HELIX structural STEP kit in millimetres.")
    raw = read("structure.step", manifest["assembly"]["sha256"], 64)
    packet = decode(raw)
    if not packet.installation_sha256:
        raise ValueError("Re-export the HELIX STEP kit with measured installation patches.")
    path = json.loads(read("load-path.json", packet.installation_sha256))
    plan = manifest["connections"]["plan"]
    if (path["units"] != "SI" or
            path["design_sha256"] != packet.design_sha256 or packet.design_sha256 != manifest["design_sha256"]
            or packet.design_sha256 != plan["design_sha256"] or
            digest(plan) != packet.plan_sha256 or packet.plan_sha256 != path["plan_sha256"]):
        raise ValueError("Structural geometry and plan revisions disagree.")
    surface = path.get("surface_sha256")
    if surface is not None:
        read("preview.npz", surface, 48)
    parts = path["parts"]
    names = [p["name"] for p in parts]
    if names != packet.bodies or len(names) < 2 or len(set(n.casefold() for n in names)) != len(names):
        raise ValueError("Invalid fitted part inventory.")
    for item in parts:
        read("part-"+item["name"]+".step", item["sha256"], 64)

    def rows(name):
        return list(csv.DictReader(StringIO(read(name, path["schedules"][name]).decode("utf-8"))))

    contacts, holes, bores = rows("connections.csv"), rows("fasteners.csv"), rows("bores.csv")
    if (len(contacts) != len(plan["joints"]) or set(plan["joints"]) != set(path["patches"])
            or {r["id"] for r in contacts} != set(plan["joints"]) or len(contacts) > 2048):
        raise ValueError("Connection inventory differs from the design.")
    dense = path.get("bond_patches", {})
    if not isinstance(dense, dict) or (dense and set(dense) != {
            row["id"] for row in contacts if row["method"] in ("Bonded", "Hybrid")}):
        raise ValueError("Invalid adhesive quadrature inventory.")
    for row in contacts:
        key = row["id"]
        if key in dense:
            sites = np.asarray(dense[key], dtype=float)
            if (sites.ndim != 2 or sites.shape[1] != 4 or not 1 <= len(sites) <= 1024
                    or not np.isfinite(sites).all() or sites[:, 3].min() <= 0
                    or not np.isclose(sites[:, 3].sum()*1.e6, float(row["area_mm2"]), atol=1.e-6)):
                raise ValueError(f"Bad adhesive integration area for {key}.")
        sample = np.array(path["patches"][key], dtype=float)
        if (sample.ndim != 2 or sample.shape[1] != 4 or not 1 <= len(sample) <= 64
                or not np.isfinite(sample).all() or np.min(sample[:, 3]) <= 0
                or not np.isclose(sum(sample[:, 3])*1.e6, float(row["area_mm2"]), atol=1.e-6)
                or row["a"] not in names or row["contact_body"] not in names
                or row["a"]+"|"+row["b"] != key or row["method"] != plan["joints"][key]["method"]):
            raise ValueError(f"Invalid integration patch for {key}.")
    return dict(surface_sha256=surface, step_sha256=sha256(raw).hexdigest(), design_sha256=packet.design_sha256,
                plan_sha256=packet.plan_sha256, parts=parts, plan=plan, contacts=contacts, holes=holes,
                installation=inventory(path, plan, parts),
                service=path.get("installation", {}).get("service", []),
                bores=bores, patches=path["patches"], bond_patches=dense)


def source_cards(kit):
    cards = dict(kit["plan"]["materials"])
    for part in kit["parts"]:
        if part["role"] == "hatch" and part["parent"] in cards:
            cards[part["name"]] = cards[part["parent"]]
    return cards


def materials(kit, setup):
    names = {p["name"] for p in kit["parts"]}
    if (setup.reviewed_step_sha256 != kit["step_sha256"] or
            not (set(setup.overrides) | set(setup.forces_n) | {s.part for s in setup.supports}) <= names):
        raise ValueError("The selected STEP, support, load or material assignment changed.")
    original = source_cards(kit)
    for member, evidence in setup.card_evidence.items():
        from .fitted_sections import material_record
        card, ref = material_record(evidence["document"], original.get(member, {}))
        if ref != evidence["ref"] or setup.overrides.get(member) != card:
            raise ValueError("Material revision or properties changed. Rebuild the installed baseline.")
    cards = {}
    missing = []
    for n in names:
        if n in setup.overrides:
            cards[n] = setup.overrides[n]
            continue
        card = original.get(n, {})
        if any(card.get(k) is None for k in Card.model_fields):
            missing.append(n)
        else:
            cards[n] = Card.model_validate({k: card[k] for k in Card.model_fields}, strict=True)
    if missing:
        raise ValueError("Assign complete isotropic materials to "+", ".join(sorted(missing)))
    return cards


def proposed_seats(kit):
    """Return candidates only. A reviewer must accept or edit these before meshing."""
    names = {p["name"] for p in kit["parts"]}
    seats = []

    def add(a, b):
        if a in names and b in names:
            seats.append(Seat(a=a, b=b, search_mm=8., total_n_m=1.e8))
    for part in kit["parts"]:
        n, role = part["name"], part["role"]
        if role == "hatch":
            add(n, part["parent"])
        if role == "skin" and ".Tail." in n:
            add(n, "Fuselage.Skin")
        if role == "spar":
            for side in ("Left", "Right"):
                if n.endswith(("Through", side)):
                    add(n, f"Wing.{side}.Skin")
            if n.endswith("Through"):
                add(n, "Fuselage.Skin")
        if role == "control_surface":
            if n.startswith("Wing.Control.Surface."):
                panel = "Wing."+n.rsplit(".", 1)[1]
            else:
                panel = n.removesuffix(".Control.Surface")
            add(n, panel+".Skin")
            for pin in names:
                if pin.casefold() == ("Hinge.spar."+panel).casefold():
                    add(pin, n)
    return seats
