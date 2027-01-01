"""Compare a verified HELIX print selection with weighed hardware and coupons."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, StringConstraints

from .models import Record

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Positive = Annotated[float, Field(strict=True, gt=0, le=1e10)]
Vector = tuple[float, float, float]


class Measurement(Record):
    specimen: Label
    mass_g: Positive
    cg_mm: Vector
    uncertainty_g: float = Field(ge=0)
    uncertainty_mm: float = Field(ge=0)


class Coupons(Record):
    build_sha256: Digest
    specimens: tuple[Label, Label, Label]
    source: Label
    young_mpa: tuple[Positive, Positive, Positive]
    tension_mpa: tuple[Positive, Positive, Positive]
    uncertainty_pct: float = Field(ge=0, lt=100)
    card_sha256: Digest


class Part(Measurement):
    step_sha256: Digest
    profile_sha256: Digest
    printer: Label
    material: Label
    foundry_revision: Label
    foundry_sha256: Digest
    orientation_deg: Vector
    coupons: Coupons | None = None


class Evidence(Record):
    format: Literal["anvil-printed-evidence-1"]
    provenance: Literal["manufactured", "measured"]
    source: Label
    job_sha256: Digest
    mass_limit_pct: Positive
    cg_limit_mm: Positive
    coupon_limit_pct: Positive
    parts: dict[str, Part] = Field(min_length=1, max_length=1024)
    assembly: Measurement


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def build_digest(job, part):
    return digest(dict(job_sha256=job, **part.model_dump(include={
        "step_sha256", "profile_sha256", "printer", "material", "foundry_revision",
        "foundry_sha256", "orientation_deg"})))


def compare(rows, evidence, job_sha256, cards=None):
    cfg = Evidence.model_validate(evidence)
    if cfg.parts.keys() != rows.keys() or job_sha256 != cfg.job_sha256:
        raise ValueError("Job or part selection changed.")
    cards = cards or {}
    if set(cards) != {n for n,p in cfg.parts.items() if p.coupons}:
        raise ValueError("Pair each coupon set with one directional card.")
    ids = set()

    def identify(name):
        key = name.casefold()
        if key in ids:
            raise ValueError("Repeated specimen ID.")
        ids.add(key)

    def check(mass, center, obs):
        identify(obs.specimen)
        delta = center - np.asarray(obs.cg_mm)
        bound = float(np.linalg.norm(delta)) + obs.uncertainty_mm
        pct = 100*(abs(mass-obs.mass_g)+obs.uncertainty_g)/obs.mass_g
        if not np.isfinite([pct, bound]).all():
            raise ValueError("Invalid measurement scale.")
        return dict(mass_g=mass, mass_error_g=mass-obs.mass_g, mass_bound_pct=pct,
                    cg_mm=center.tolist(), cg_error_mm=delta.tolist(), cg_bound_mm=bound,
                    within_bounds=pct <= cfg.mass_limit_pct and bound <= cfg.cg_limit_mm)

    parts, total, moment = {}, 0., np.zeros(3)
    for name,row in rows.items():
        p = cfg.parts[name]
        if p.step_sha256 != row["sha256"] or p.profile_sha256 != digest(row["profile"]):
            raise ValueError(f"Geometry or profile changed for {name}.")
        mass, center = 1000*row["mass_kg"], 1000*np.asarray(row["cg_m"])
        total += mass
        moment += mass*center
        key = build_digest(job_sha256, p)
        item = parts[name] = dict(**check(mass, center, p), build_sha256=key, mode=row["mode"])
        if p.coupons:
            c, card = p.coupons, cards[name]
            if c.build_sha256 != key or card["step_sha256"] != p.step_sha256 or digest(card) != c.card_sha256:
                raise ValueError("Coupon build or card changed.")
            for specimen in c.specimens:
                identify(specimen)
            for field in ("young_mpa", "tension_mpa"):
                measured = np.asarray(getattr(c, field))
                predicted = np.asarray(card[field])
                if predicted.shape != (3,) or not np.isfinite(predicted).all() or min(predicted) <= 0:
                    raise ValueError("Supply three positive directional values.")
                error = 100*(predicted/measured-1.)
                item[field+"_error_pct"] = error.tolist()
                item["within_bounds"] &= bool(np.all(abs(error)+c.uncertainty_pct <= cfg.coupon_limit_pct))
    assembly = check(total, moment/total, cfg.assembly)
    passed = all(p["within_bounds"] for p in [assembly,*parts.values()])
    return dict(parts=parts, assembly=assembly, within_bounds=passed, evidence=cfg.model_dump(),
                coupons_complete=len(cards)==len(parts), disposition="software check only"
                if cfg.provenance == "manufactured" else "review measurements", sizing_on_hold=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("kit", "job"):
        parser.add_argument(name, type=Path)
    parser.add_argument("evidence", nargs="?", type=Path, help="Omit to emit a blank measurement form")
    parser.add_argument("--cards", type=Path, help="JSON object keyed by part")
    args = parser.parse_args()
    try:
        from .printed_cad import read_printed
    except ImportError as exc:
        parser.error(f"Install the HELIX printed CAD reader to validate the kit ({exc}).")
    with args.job.open("rb") as stream:
        job = sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            job.update(block)
    rows = read_printed(args.kit)
    if args.evidence is None:
        blank = dict(specimen="", mass_g=None, cg_mm=[None]*3, uncertainty_g=None, uncertainty_mm=None)
        parts = {name:dict(**blank, step_sha256=r["sha256"], profile_sha256=digest(r["profile"]),
                           printer="", material="", foundry_revision="", foundry_sha256="",
                           orientation_deg=[None]*3) for name,r in rows.items()}
        print(json.dumps(dict(format="anvil-printed-evidence-1", provenance="manufactured", source="",
                              job_sha256=job.hexdigest(), parts=parts, assembly=blank,
                              mass_limit_pct=None, cg_limit_mm=None, coupon_limit_pct=None), indent=2))
        return 0
    result = compare(rows, json.loads(args.evidence.read_text("utf8")), job.hexdigest(),
                     json.loads(args.cards.read_text("utf8")) if args.cards else None)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["within_bounds"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
