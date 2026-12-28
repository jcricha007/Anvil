"""Static equipment loads from the HELIX installation, independent of CAD runtimes."""
from typing import Annotated

import numpy as np
from pydantic import Field, FiniteFloat, StrictBool

from .models import Record

Coordinate = Annotated[FiniteFloat, Field(strict=True, ge=-1000., le=1000.)]
KEY = r"[A-Za-z][A-Za-z0-9_-]{0,39}$"
OTHER = "Other installed mass"


class Point(Record):
    name: str = Field(pattern=r"^(Avionics|Servo|Battery|Payload)\."+KEY)
    mass_kg: FiniteFloat = Field(strict=True, ge=1.e-6, le=10000.)
    cg_m: tuple[Coordinate, Coordinate, Coordinate]


class SystemPoint(Record):
    name: str = Field(pattern=r"^(Tank|Conduit|Supply|Vent|Fuel|LineFuel)\."+KEY)
    mass_kg: FiniteFloat = Field(strict=True, gt=0.)
    cg_m: tuple[Coordinate, Coordinate, Coordinate]
    inertia_kg_m2: list[tuple[FiniteFloat, FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=3)


class Cut(Record):
    name: str = Field(pattern=r"^(Opening|Hatch)\."+KEY)
    skin: str = Field(max_length=100, pattern=r"\.Skin$")


class Rim(Record):
    axis: str = Field(pattern=r"^[+-][XYZ]$")
    width_mm: FiniteFloat = Field(ge=.1, le=200.)
    depth_mm: FiniteFloat = Field(ge=.01, le=50.)


class Service(Cut):
    gap_mm: FiniteFloat = Field(ge=0., le=25.)
    rim: Rim | None = None


class Inventory(Record):
    service: list[Service] = Field(default_factory=list, max_length=96)
    layout_sha256: str = Field(pattern="^[0-9a-f]{64}$")
    equipment: list[Point] = Field(max_length=96)
    excluded_cuts: list[Cut] = Field(max_length=96)


class OtherMass(Record):
    kg: FiniteFloat = Field(strict=True, ge=1.e-6, le=1.e6)
    cg_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Mount(Record):
    part: str = Field(min_length=1, max_length=128)
    centre_mm: tuple[FiniteFloat, FiniteFloat, FiniteFloat]
    radius_mm: FiniteFloat = Field(gt=0., le=1000.)


class Attachment(Mount):
    stiffness_n_m: FiniteFloat = Field(gt=0., le=1.e13)


class MountGroup(Record):
    patches: list[Attachment] = Field(min_length=2, max_length=12)


def patches(mount):
    return mount.patches if isinstance(mount, MountGroup) else [mount]


class Review(Record):
    # A null entry is an explicit exclusion. Missing decisions are never inferred.
    mounts: dict[str, Mount | MountGroup | None] = Field(max_length=320)
    systems_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    nominal_skins: StrictBool = False


def inventory(path, plan, parts):
    version = path["version"]
    if type(version) is not int or version not in (1, 2, 3, 4) or ("installation" in path) != (version >= 2):
        raise ValueError("Unsupported installed load record. Export a new HELIX kit.")
    equipment, cuts = [], []
    if version >= 2:
        record = Inventory.model_validate(path["installation"])
        if ((version != 4 and (version == 3) != bool(record.service)) or (version >= 3 and record.excluded_cuts)):
            raise ValueError("Service geometry and installation version disagree.")
        expected = {r.name: r.skin for r in record.service if r.name.startswith("Hatch.")}
        actual = {p["name"]: p["parent"] for p in parts if p["role"] == "hatch"}
        if expected != actual:
            raise ValueError("Service hatches differ from the installed solids.")
        items = [*record.equipment, *record.excluded_cuts, *record.service]
        keys = {r.name.split(".", 1)[1].casefold() for r in items}
        skins = {p["name"] for p in parts if p["role"] == "skin"}
        if (not items and version < 4) or len(items) > 96 or len(keys) != len(items) or any(
                r.skin not in skins for r in [*record.excluded_cuts, *record.service]):
            raise ValueError("Review duplicate IDs or unmatched skin edits in the installed load record.")
        equipment = [p.model_dump(mode="json") for p in record.equipment]
        cuts = [c.model_dump() for c in record.excluded_cuts]
    if "equipment" in plan:
        other = OtherMass.model_validate(plan["equipment"])
        if max(map(abs, other.cg_mm)) > 1.e6:
            raise ValueError("Invalid centroid for other installed mass.")
        equipment.append(dict(name=OTHER, mass_kg=other.kg, cg_m=[v/1000 for v in other.cg_mm]))
    result = dict(equipment=equipment, excluded_cuts=cuts)
    if (version == 4) != ("systems" in path):
        raise ValueError("Systems installation needs load path v4.")
    if version == 4:
        from hashlib import sha256
        import json
        data = dict(path["systems"])
        pin = data.pop("sha256")
        encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
        if (sha256(encoded).hexdigest() != pin or data["version"] != 1 or data["units"] != "SI"
                or data["cuts_in_structure"] is not True or not 1 <= len(data["components"]) <= 128):
            raise ValueError("Invalid Systems mass or machining record.")
        members = {p["name"] for p in parts}
        masses = [SystemPoint.model_validate(x) for x in data["components"]]
        names = {m.name for m in masses}
        if (len(names) != len(masses) or any(
                cut["member"] not in members or cut["route"] not in names for cut in data["openings"])
                or not np.isclose(sum(m.mass_kg for m in masses), data["states"]["selected"]["mass_kg"],
                                  rtol=1.e-8, atol=1.e-10)):
            raise ValueError("Unmatched Systems bodies, penetrations or mass.")
        equipment.extend(p.model_dump(mode="json", exclude={"inertia_kg_m2"}) for p in masses)
        result.update(systems_sha256=pin, fuel_states=data["states"])
    return result


def validate_review(kit, review, *, legacy=False):
    items = kit["installation"]
    names = {p["name"] for p in items["equipment"]}
    cuts = bool(items["excluded_cuts"])
    if items.get("systems_sha256") != getattr(review, "systems_sha256", None):
        raise ValueError("Review the current HELIX Systems masses, fuel state and omitted hardware.")
    if review is None:
        if cuts or (names and not (legacy and names == {OTHER})):
            raise ValueError("Review each HELIX mass and any nominal skins under Equipment.")
        return
    if not (names or cuts) or set(review.mounts) != names:
        raise ValueError("Assign a mount or choose Exclude for each HELIX mass under Equipment.")
    if review.nominal_skins != cuts:
        raise ValueError("Review the omitted HELIX skin cuts under Equipment.")
    members = {p["name"] for p in kit["parts"]}
    if any(p.part not in members for m in review.mounts.values() if m for p in patches(m)):
        raise ValueError("Select an installed structural member for each equipment mount.")


def patch_nodes(x, ids, mount):
    centre = np.asarray(mount.centre_mm)*.001
    distance = np.linalg.norm(x[ids]-centre, axis=1)
    return ids[distance <= mount.radius_mm*.001]


def distribute(points, cg, force, weights=None):
    """Rigid equipment with isotropic springs and fixed bases during load allocation."""
    if len(points) < 3:
        raise ValueError("Select at least three surface nodes for the equipment mount.")
    if weights is not None:
        weights = np.asarray(weights, dtype=float)
        if (weights.shape != (len(points),) or not np.isfinite(weights).all()
                or np.min(weights) <= 0):
            raise ValueError("Invalid attachment stiffness.")
        weights = weights/weights.sum()
    mean = np.average(points, axis=0, weights=weights)
    d = points-mean
    # Weighted centroid eliminates translation/rotation coupling. Keep the
    # original unweighted arithmetic for replay of single-patch studies.
    gram = d.T@d if weights is None else d.T@(weights[:, None]*d)
    j = np.eye(3)*np.trace(gram)-gram
    values = np.linalg.eigvalsh(j)
    if values[0] <= 1.e-8*values[-1]:
        raise ValueError("Equipment mount nodes are collinear or poorly spaced. Review the patch.")
    omega = np.linalg.solve(j, np.cross(cg-mean, force))
    loads = (force/len(points)+np.cross(omega, d) if weights is None
             else weights[:, None]*(force+np.cross(omega, d)))
    if (not np.isfinite(loads).all() or not np.allclose(loads.sum(axis=0), force, rtol=1.e-9, atol=1.e-10)
            or not np.allclose(np.cross(points-cg, loads).sum(axis=0), 0.,
                               atol=1.e-10*max(1., np.linalg.norm(force)*np.linalg.norm(cg-mean)))):
        raise ValueError("Equipment mount failed force or moment balance. Review the patch.")
    return loads


def apply(kit, setup, x, cells, bodies, load, *, elastic=None, override=None):
    from .fitted_elasticity import wrench
    from .fitted_pressure import boundary
    installation = kit["installation"]
    by_name = {b["name"]: b for b in bodies}
    surfaces = {}
    active, excluded = [], []
    acceleration = np.subtract(setup.gravity, setup.frame)
    for item in installation["equipment"]:
        name = item["name"]
        mount = setup.equipment.mounts[name]
        if mount is None:
            excluded.append(item)
            continue
        group = patches(mount)
        selections = []
        for patch in group:
            if patch.part not in surfaces:
                b = by_name[patch.part]
                faces = boundary(cells[b["first"]:b["stop"]])
                surfaces[patch.part] = np.unique(faces)
            selected = patch_nodes(x, surfaces[patch.part], patch)
            if not len(selected):
                raise ValueError(f"{name} has no surface nodes on {patch.part}.")
            selections.append(selected)
        ids = np.concatenate(selections)
        if len(np.unique(ids)) != len(ids):
            raise ValueError(f"Overlapping attachment nodes for {name}. Separate the mount patches.")
        weights = None
        if len(group) > 1:
            weights = np.concatenate([np.full(len(ix), p.stiffness_n_m/len(ix))
                                      for p, ix in zip(group, selections, strict=True)])
        try:
            cg = np.asarray(item["cg_m"])
            forces = distribute(x[ids], cg, item["mass_kg"]*(override(cg) if override else acceleration), weights)
        except ValueError as exc:
            raise ValueError(f"{name} / {exc}") from exc
        if elastic is not None and weights is not None:
            from .fitted_interfaces import ElasticMount
            elastic.append(ElasticMount(x, ids, weights, forces, name, group, selections))
        load[ids] += forces
        result = dict(**item, part=" + ".join(p.part for p in group), nodes=len(ids),
                      patch_mean_m=x[ids].mean(axis=0).tolist(), **wrench(x[ids], forces, setup.origin_m))
        if weights is not None:
            result["attachments"] = []
            first = 0
            for patch, ix in zip(group, selections, strict=True):
                sub = forces[first:first+len(ix)]
                result["attachments"].append(dict(part=patch.part, nodes=len(ix),
                    patch_mean_m=x[ix].mean(axis=0).tolist(), stiffness_n_m=patch.stiffness_n_m,
                    peak_extension_m=float(np.linalg.norm(sub, axis=1).max()*len(ix)/patch.stiffness_n_m),
                    **wrench(x[ix], sub, setup.origin_m)))
                first += len(ix)
        active.append(result)
    return dict(mass_kg=sum(p["mass_kg"] for p in active), applied=active, excluded=excluded,
                excluded_cuts=installation["excluded_cuts"])
