"""Postprocess verified installed studies without modifying the retained solution."""
import json
from pathlib import Path

import numpy as np
from pydantic import Field, FiniteFloat, field_validator

from .beam_archives import _bytes
from .fitted_case import digest
from .models import Record


class Allowable(Record):
    card_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    yield_mpa: FiniteFloat = Field(strict=True, gt=0.)
    basis: str = Field(min_length=1, max_length=240)

    @field_validator("basis")
    @classmethod
    def reference(cls, value):
        if not value.strip():
            raise ValueError("Supply the source of the yield allowable.")
        return value.strip()


def foundry_limit(evidence):
    """Accept only a design allowable on the already validated installed card."""
    entry = evidence.get("document", {}).get("properties", {}).get("yield_strength", {})
    if entry.get("basis") != "design_allowable" or entry.get("unit") != "Pa":
        raise ValueError("Rebuild with a FOUNDRY yield design allowable in Pa.")
    ref = evidence["ref"]
    basis = f"FOUNDRY {ref['id']} revision {ref['revision']} / {entry.get('conditions', '')}"
    return Allowable(yield_mpa=entry["value"]*1.e-6, basis=basis[:240], card_sha256=digest(evidence))


class Criteria(Record):
    safety_factor: FiniteFloat = Field(default=1., strict=True, ge=1.)
    tolerance_percent: FiniteFloat = Field(default=5., strict=True, gt=0., le=100.)
    allowables: dict[str, Allowable] = Field(default_factory=dict)


def replay_three(request, progress):
    """Use normal replay, independent stress recovery and physical identity checks."""
    from .fitted_verification import series
    root = Path(request["directory"])
    paths = [Path(request[key]) for key in ("coarse", "middle", "directory")]
    if len({path.resolve() for path in paths}) != 3:
        raise ValueError("Choose three distinct solved meshes, coarsest first.")

    def check_report():
        report = json.loads(_bytes(root/"solution"/"report.json", 32*1024**2))
        if report["preview_sha256"] != request["pin"] or digest(report) != request["report"]:
            raise ValueError("The selected solution changed. Reopen the finest study.")

    check_report()
    levels = series(paths, progress=progress)["studies"]
    check_report()
    if levels[-1]["preview_sha256"] != request["pin"]:
        raise ValueError("The finest preview changed during comparison.")
    return compact(levels)


def compact(levels):
    from .fitted_verification import successive
    if len(levels) != 3:
        raise ValueError("A member trend needs three solved meshes.")
    steps = [successive(a, b)["step"] for a, b in zip(levels, levels[1:])]
    if steps[0] != steps[1] or steps[0] == "order":
        raise ValueError("Use the same refinement method and element order for both steps.")
    result = []
    for level in levels:
        row = {key: level[key] for key in ("preview_sha256", "case_sha256", "size_mm", "cells",
                                            "element_type", "refinement", "skin_probe")}
        row["focus"] = level.get("focus")
        row["members"] = {name: {key: p[key] for key in ("cells", "peak_von_mises_pa",
            "max_displacement_m", "peak_centre_m", "peak_edge_m")} for name, p in level["members"].items()}
        result.append(row)
    return result


def trend(rows, tolerance):
    changes = []
    issues = []
    for a, b in zip(rows, rows[1:]):
        delta = {}
        if b["cells"] <= a["cells"]:
            issues.append("No cell increase")
        for key, label in (("peak_von_mises_pa", "Stress"), ("max_displacement_m", "Displacement")):
            value = abs(a[key]-b[key])/b[key] if b[key] > 0 else None
            delta[key] = value
            if value is None:
                issues.append(label+" has zero reference")
            elif value > tolerance:
                issues.append(label+" change")
        delta["peak_shift_m"] = float(np.linalg.norm(np.subtract(a["peak_centre_m"], b["peak_centre_m"])))
        if delta["peak_shift_m"] > a["peak_edge_m"]:
            issues.append("Peak moved")
        changes.append(delta)
    return dict(changes_relative_to_finer=changes, issues=list(dict.fromkeys(issues)),
                status="Review" if issues else "Stable")


def assess(parts, criteria, levels=None, *, evidence=None):
    """Screen isotropic first yield. A margin and a mesh trend are separate findings."""
    settings = Criteria.model_validate(criteria)
    if not settings.allowables.keys() <= parts.keys():
        raise ValueError("An allowable refers to a member outside this solution.")
    if levels is not None and (len(levels) != 3 or any(r["members"].keys() != parts.keys() for r in levels)):
        raise ValueError("Use the same members on three solved meshes.")
    rows = {}
    for name, part in parts.items():
        stress = part["peak_von_mises_pa"]
        displacement = part["max_displacement_m"]
        if not np.isfinite([stress, displacement]).all() or min(stress, displacement) < 0:
            raise ValueError("Invalid member stress or displacement.")
        row = rows[name] = dict(peak_von_mises_pa=stress, max_displacement_m=displacement,
                                margin=None, yield_status="No allowable", mesh=None)
        if "peak_centre_m" in part and stress > 0:
            row["peak_centre_m"] = part["peak_centre_m"]
        limit = settings.allowables.get(name)
        if limit and limit.card_sha256:
            bound = (evidence or {}).get(name)
            if not bound or foundry_limit(bound) != limit:
                raise ValueError("Yield allowable differs from the installed material revision.")
        if limit:
            if stress > 0:
                utilization = (stress*1.e-6/limit.yield_mpa)*settings.safety_factor
                if not np.isfinite(utilization) or utilization <= 0 or not np.isfinite(1./utilization):
                    raise ValueError("Yield inputs out of range.")
                row.update(margin=1./utilization-1.,
                           yield_status="Over limit" if utilization > 1. else "Within limit")
            else:
                row["yield_status"] = "Zero stress"
        if levels is not None:
            values = [r["members"][name] for r in levels]
            for key in ("peak_von_mises_pa", "max_displacement_m"):
                if not np.isclose(values[-1][key], part[key], rtol=1.e-7, atol=1.e-6 if key.endswith("pa") else 1.e-14):
                    raise ValueError("Member results differ from the finest study.")
            row["mesh"] = trend(values, settings.tolerance_percent/100.)
        holds = ["Physical correlation required"]
        if not limit or not limit.card_sha256:
            holds.append("No pinned design allowable")
        if not row["mesh"] or row["mesh"]["status"] != "Stable":
            holds.append("Unresolved mesh")
        if row["margin"] is None or row["margin"] < 0:
            holds.append(row["yield_status"])
        row.update(sizing="Sizing on hold", holds=holds)
    return rows


def report(review, criteria, levels=None):
    if levels is not None and levels[-1]["preview_sha256"] != review["pin"]:
        raise ValueError("Mesh comparison belongs to a different study.")
    rows = assess(review["parts"], criteria, levels, evidence=review.get("card_evidence"))
    return dict(format="anvil-installed-strength-v1", preview_sha256=review["pin"],
                solution_sha256=review["report"], case_name=review["case_name"],
                criterion="Isotropic von Mises first yield", materials=review["cards"],
                scope="Unqualified linear screening only. Stable indicates two steps within the selected checks.",
                convention="Margin = yield MPa / (safety factor * peak von Mises MPa) - 1",
                criteria=Criteria.model_validate(criteria).model_dump(mode="json"),
                members=rows, meshes=levels)
