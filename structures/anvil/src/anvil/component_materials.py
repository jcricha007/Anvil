"""Explicit CAD or bonded-assembly ownership for FOUNDRY material pins."""
from base64 import b64decode
from hashlib import sha256
import json
import math
import re

from .models import Material


def structural_identity(raw, bodies, center):
    """Only accept unique mass-property matches in the exact STEP revision."""
    start, _, rest = raw.partition(b"\n")
    if rest.startswith(b"/*HELIX-CONNECTIONS-1 "):
        from .helix_connections import identify
        return identify(raw, bodies)
    if not rest.startswith(b"/*HELIX-STRUCTURE-1 "):
        return None
    line, _, body = rest.partition(b"\n")
    if len(line) > 65600 or not line.endswith(b"*/"):
        raise ValueError("Invalid HELIX structure header.")
    record = json.loads(b64decode(line.split(b" ", 1)[1][:-2], validate=True))
    if record["sha256"] != sha256(start+b"\n"+body).hexdigest():
        raise ValueError("HELIX STEP changed after component capture. Re-export the structural CAD.")
    if len(bodies) != len(record["bodies"]) or len(bodies) > 128:
        return None
    matches = {}
    centers = [center(b["tag"]) for b in bodies]
    for item in record["bodies"]:
        key = item["key"]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}", key) or key in matches.values():
            raise ValueError("Invalid or duplicate HELIX component key.")
        candidates = [i for i, b in enumerate(bodies)
                      if math.isclose(item["volume_m3"], b["volume_m3"], rel_tol=1e-4, abs_tol=1e-13)
                      and math.dist(item["center_m"], centers[i]) <= 1e-5]
        if len(candidates) != 1 or candidates[0] in matches:
            return None
        matches[candidates[0]] = key
    for channel in record["channels"]:
        if (not re.fullmatch(r"Spar_[0-9]+_(Right|Left|Through)", channel["key"])
                or type(channel["stock"]) is not bool
                or (channel["key"] in matches.values()) != channel["stock"]
                or not 0 < channel["radius_m"] <= 1):
            raise ValueError("Invalid HELIX channel identity.")
        for xyz in (channel["start_m"], channel["end_m"]):
            if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz):
                raise ValueError("Invalid HELIX channel position.")
    for i, key in matches.items():
        bodies[i].update(name=key, component=key)
    return record["channels"]


def component_key(mesh):
    if mesh is None:
        return None
    meta = mesh.provenance
    info = meta.get("cad_inspection") or {}
    index = meta.get("selected_body_index")
    bodies = info.get("bodies", ())
    if (type(index) is int and 0 <= index < len(bodies) and meta.get("cad_sha256")
            and meta["cad_sha256"] == info.get("source_sha256")):
        return bodies[index].get("component")
    return None


def material_for(link):
    return Material(name=link["name"], young_modulus_pa=link["E"], poisson_ratio=link["nu"])


def assign_assembly(case, links):
    """Prepare a fresh, validated assembly. No partial update on a stale name."""
    from .assemblies import BondedAssemblyCase
    data = case.model_dump(mode="json")
    missing = set(links) - {body["name"] for body in data["bodies"]}
    if missing:
        raise ValueError("Unmatched FOUNDRY components: " + ", ".join(sorted(missing)))
    for body in data["bodies"]:
        link = links.get(body["name"])
        if link:
            body["material"] = material_for(link).model_dump(mode="json")
    return BondedAssemblyCase.model_validate(data)
