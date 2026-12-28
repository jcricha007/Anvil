"""Review recorded ANVIL structural materials against explicitly selected reference cards."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import stat
import sys

from .scoped_structural_inspection import MAX_FILE_BYTES, _json, inspect_structural_project_bytes

_CATALOG_LIMIT = 512 * 1024
_FIELDS = ("young_modulus_pa", "poisson_ratio", "density_kg_m3")


def _record(value, required, optional=()):
    if type(value) is not dict or not set(required) <= value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError("Unexpected or missing material card fields")
    return value


def _text(value, name):
    if (type(value) is not str or not value.strip() or len(value) > 400
            or any(ord(ch) < 32 for ch in value)):
        raise ValueError(f"Material card {name} must be nonempty bounded text")
    return value


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def read_material_index(raw):
    """Read immutable input bytes. Source fields are record claims, not checked online."""
    if type(raw) is not bytes or len(raw) > _CATALOG_LIMIT:
        raise ValueError("Material index exceeds byte budget")
    catalog = _record(_json(raw), ("schema_version", "cards"))
    version = catalog["schema_version"]
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Expected material index schema version 1 or 2")
    cards = catalog["cards"]
    if type(cards) is not list or not 1 <= len(cards) <= 200:
        raise ValueError("Material index must contain 1 to 200 cards")
    indexed = {}
    for entry in cards:
        common = ("id", "label", "condition", "source")
        family = entry.get("family") if type(entry) is dict and version == 2 else None
        if version == 1:
            card = _record(entry, (*common, "properties"))
        elif family == "aerospace_alloy":
            card = _record(entry, (*common, "family", "grade", "product_form", "properties"))
            _text(card["grade"], "grade")
            _text(card["product_form"], "product form")
        elif family == "composite":
            card = _record(entry, (*common, "family", "material_system", "form", "layup_reference"))
            for field in ("material_system", "form", "layup_reference"):
                _text(card[field], field)
        else:
            raise ValueError("Select aerospace_alloy or composite for each schema-2 card")
        key = card["id"]
        if type(key) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", key) or key in indexed:
            raise ValueError("Invalid or duplicate material card ID")
        for name in ("label", "condition"):
            _text(card[name], name)
        source = _record(card["source"], ("reference", "locator", "revision"))
        for name, value in source.items():
            _text(value, name)
        if family == "composite":
            indexed[key] = card
            continue
        values = _record(card["properties"], _FIELDS[:2], _FIELDS[2:])
        e, nu = values["young_modulus_pa"], values["poisson_ratio"]
        if not _positive(e) or type(nu) not in (int, float) or not -1 < nu < 0.5:
            raise ValueError("Material card requires positive Young modulus and -1 < Poisson ratio < 0.5")
        if "density_kg_m3" in values and not _positive(values["density_kg_m3"]):
            raise ValueError("Material card density must be positive")
        indexed[key] = card
    return indexed


def review_materials(project_bytes, *, catalog_bytes=None, assignments=None):
    """Compare exact numeric values without changing the project or inferring provenance."""
    project = inspect_structural_project_bytes(project_bytes)
    assignments = dict(assignments or {})
    if assignments and catalog_bytes is None:
        raise ValueError("An explicit catalog is required to compare assigned cards")
    catalog = {} if catalog_bytes is None else read_material_index(catalog_bytes)
    bodies = {row["name"]: row["material"] for row in project["bodies"]}
    if assignments.keys() - bodies.keys():
        raise ValueError("Material assignment names a body not in the project")
    if any(key not in catalog for key in assignments.values()):
        raise ValueError("Material assignment names an unknown card")
    rows = []
    for name, material in bodies.items():
        saved = {key: material[key] for key in _FIELDS[:2]}
        row = {"body": name, "saved_label": material["name"], "saved_properties": saved,
               "saved_provenance": "not_recorded", "density_in_static_project": "not_stored",
               "comparison": "not_requested"}
        if name in assignments:
            card = catalog[assignments[name]]
            if card.get("family") == "composite":
                row.update(reference_card=card, comparison="composite_not_comparable_to_isotropic")
            else:
                differences = [key for key in saved if saved[key] != card["properties"][key]]
                row.update(reference_card=card, different_properties=differences,
                           comparison="different" if differences else "equal_recorded_values")
        rows.append(row)
    return {"schema_version": 1, "project_sha256": project["source_sha256"],
            "material_index_sha256": sha256(catalog_bytes).hexdigest() if catalog_bytes is not None else None,
            "units": {"young_modulus_pa": "Pa", "poisson_ratio": "dimensionless", "density_kg_m3": "kg/m^3"},
            "bodies": rows, "reference_source_verification": "not_performed",
            "engineering_qualification": "not_assessed"}


def _read(path, limit):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Select a regular input file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds byte budget")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--catalog", type=Path, help="explicitly selected material index JSON")
    parser.add_argument("--map", action="append", metavar="BODY=CARD", default=[],
                        help="compare one named body to one exact card ID; repeatable")
    args = parser.parse_args(argv)
    try:
        assignments = {}
        for entry in args.map:
            body, separator, card = entry.partition("=")
            if not separator or not body or not card or body in assignments:
                raise ValueError("Each --map needs a distinct BODY=CARD assignment")
            assignments[body] = card
        report = review_materials(_read(args.project, MAX_FILE_BYTES), assignments=assignments,
                                  catalog_bytes=_read(args.catalog, _CATALOG_LIMIT) if args.catalog else None)
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return int(any(row["comparison"] not in {"not_requested", "equal_recorded_values"}
                   for row in report["bodies"]))


if __name__ == "__main__":
    raise SystemExit(main())
