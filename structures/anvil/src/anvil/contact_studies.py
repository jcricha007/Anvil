"""Separate mesh sensitivity from finite contact-penalty compliance.

Every comparison is reconstructed from checked native child runs. These studies
measure sensitivity of the supported uniform-pressure problem, not arbitrary
contact convergence or a Richardson/GCI estimate.
"""

import csv
import hashlib
import re
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .models import Record, CaseError
from .contact import ContactRecipe, ContactRequest, prepare_contact
from .contact_runs import solve_contact, read_contact_run
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget, _path
from .nonlinear_archives import _outside
from .beam_archives import _bytes, _json, _same
from .mystran_native import MAX_WORK_BYTES, NativeCheckError
from .io import case_digest
from .mesh_refinement import face_spacing


def default_recipe():
    return ContactRecipe(right_young_pa=70e9, poisson_ratio=0.3)


class ContactStudy(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["contact_sensitivity"] = "contact_sensitivity"
    recipe: ContactRecipe = Field(default_factory=default_recipe)
    mesh_factors: list[FiniteFloat] = Field(
        default_factory=lambda: [1.2, 1.0, 0.75], min_length=3, max_length=3
    )
    penalty_factors: list[FiniteFloat] = Field(
        default_factory=lambda: [0.1, 1.0, 10.0], min_length=3, max_length=3
    )
    mesh_relative_limit: FiniteFloat = Field(default=0.005, gt=0, le=0.1)
    penalty_relative_limit: FiniteFloat = Field(default=0.005, gt=0, le=0.1)

    @model_validator(mode="after")
    def valid_plan(self):
        if (
            not 2
            >= self.mesh_factors[0]
            > self.mesh_factors[1]
            > self.mesh_factors[2]
            >= 0.5
        ):
            raise ValueError(
                "Three mesh factors must decrease strictly within [0.5, 2]."
            )
        if (
            not 0
            < self.penalty_factors[0]
            < self.penalty_factors[1]
            == 1
            < self.penalty_factors[2]
        ):
            raise ValueError(
                "Three penalty factors must increase strictly with the middle factor equal to 1."
            )
        if max(self.recipe.approach_targets_m) <= self.recipe.initial_gap_m:
            raise ValueError(
                "A sensitivity study needs a closing target beyond the initial gap."
            )
        for series in ("mesh", "penalty"):
            for i in range(3):
                self.recipe_at(series, i)
        return self

    def recipe_at(self, series, level):
        if (
            series not in ("mesh", "penalty")
            or type(level) is not int
            or not 0 <= level < 3
        ):
            raise CaseError("Invalid contact study series/level.")
        data = self.recipe.model_dump()
        factor = self.mesh_factors[level if series == "mesh" else 2]
        for key in ("left_mesh_size_m", "right_mesh_size_m", "interface_size_m"):
            if data[key] is not None:
                data[key] *= factor
        if series == "penalty":
            data["penalty_pa_per_m"] *= self.penalty_factors[level]
        return ContactRecipe.model_validate(data)


def target_samples(loaded):
    """Select the final accepted increment at every requested target, not a peak."""
    p = loaded["request"].recipe
    out = []
    for i, approach in enumerate(p.approach_targets_m, 1):
        matches = [f for f in loaded["result"]["frames"] if f["native_step"] == i * 10]
        if not matches or abs(matches[-1]["pseudo_time"] - i) > 2e-7:
            raise CaseError("Study child is missing a terminal target frame.")
        f = matches[-1]
        if not np.isclose(f["approach_m"], approach, rtol=0, atol=1e-12):
            raise CaseError("Study target motion does not match the request.")
        out.append(
            dict(
                target=i,
                approach_m=approach,
                state=f["state"],
                force_n=f["contact_force_on_right_n"][0],
                pressure_pa=f["pressure_range_pa"][1],
                gap_m=f["signed_gap_m"],
                strain_energy_j=f["strain_energy_j"],
                penalty_energy_j=f["penalty_energy_j"],
            )
        )
    return out


def compare_samples(a, b, scales):
    if len(a) != len(b) or any(
        x["target"] != y["target"] or x["approach_m"] != y["approach_m"]
        for x, y in zip(a, b)
    ):
        raise CaseError("Cannot compare different contact load histories.")
    return {
        key: max(abs(x[key] - y[key]) for x, y in zip(a, b)) / scale
        for key, scale in scales.items()
    }


def derive_study(root, plan, report):
    records = report.get("records")
    if not isinstance(records, dict) or set(records) != {"mesh", "penalty"}:
        raise CaseError("Invalid contact study records.")
    for series in records:
        if not isinstance(records[series], list) or len(records[series]) != 3:
            raise CaseError("Each contact series requires three levels.")
        if any(
            not isinstance(n, str)
            or not re.fullmatch(r"solves/contact-[A-Za-z0-9_.-]+", n)
            for n in records[series]
        ):
            raise CaseError("Unsafe contact child path.")
    names = records["mesh"] + records["penalty"]
    if len(set(names)) != 5 or records["penalty"][1] != records["mesh"][2]:
        raise CaseError("Only the finest mesh/base penalty child may be shared.")
    cache, rows, identities = {}, {}, set()
    mesh_fingerprints = []
    for series in ("mesh", "penalty"):
        rows[series] = []
        for level, name in enumerate(records[series]):
            if name not in cache:
                cache[name] = read_contact_run(_path(root, name))
            loaded = cache[name]
            r = loaded["request"]
            expected = plan.recipe_at(series, level)
            if case_digest(r.recipe) != case_digest(expected):
                raise CaseError(
                    "Contact study child recipe differs from its planned level."
                )
            fingerprints = (case_digest(r.left), case_digest(r.right))
            if series == "mesh":
                mesh_fingerprints.append(fingerprints)
            elif fingerprints != mesh_fingerprints[-1]:
                raise CaseError(
                    "Penalty series must reuse exactly the finest mesh pair."
                )
            areas, facets = [], []
            for b, mesh in enumerate((r.left, r.right)):
                geometry = expected.geometry(b)
                if mesh.provenance.get(
                    "gmsh_version"
                ) != "4.15.2" or not geometry.matches_provenance(mesh.provenance.get("geometry")):
                    raise CaseError(
                        "Contact study mesh provenance differs from its planned size/geometry."
                    )
                metrics = face_spacing(mesh, geometry)
                areas.append(metrics[["xmax", "xmin"][b]]["median_facet_area_m2"])
                facets.append(metrics[["xmax", "xmin"][b]]["facets"])
            identities.add(loaded["report"]["executable_sha256"])
            rows[series].append(
                dict(
                    level=level + 1,
                    run_directory=name,
                    request_sha256=case_digest(r),
                    elements=len(r.left.tetrahedra) + len(r.right.tetrahedra),
                    left_mesh_size_m=expected.left_mesh_size_m,
                    right_mesh_size_m=expected.right_mesh_size_m,
                    interface_median_areas_m2=areas,
                    interface_facets=facets,
                    body_elements=[len(r.left.tetrahedra), len(r.right.tetrahedra)],
                    penalty_pa_per_m=expected.penalty_pa_per_m,
                    samples=target_samples(loaded),
                )
            )
    if len(identities) != 1 or len(set(mesh_fingerprints)) != 3:
        raise CaseError("Require one solver executable and three distinct mesh pairs.")
    p = plan.recipe
    refs = [p.reference(a) for a in p.approach_targets_m]
    # Normalize by peak scales over the whole history, including open targets.
    scales = dict(
        force_n=max(1e-12, max(r["force_n"] for r in refs)),
        pressure_pa=max(1e-12, max(r["pressure_pa"] for r in refs)),
        gap_m=max(max(abs(a) for a in p.approach_targets_m), 1e-12),
        strain_energy_j=max(1e-20, max(r["strain_energy_j"] for r in refs)),
        penalty_energy_j=max(
            1e-20, max(r["strain_energy_j"] + r["penalty_energy_j"] for r in refs)
        ),
    )
    mesh_changes = [
        compare_samples(
            rows["mesh"][i]["samples"], rows["mesh"][i + 1]["samples"], scales
        )
        for i in range(2)
    ]
    refinement_realized = all(
        all(
            a > b
            for a, b in zip(
                rows["mesh"][i + 1]["body_elements"], rows["mesh"][i]["body_elements"]
            )
        )
        and sum(rows["mesh"][i + 1]["interface_facets"])
        > sum(rows["mesh"][i]["interface_facets"])
        and all(
            a >= b
            for a, b in zip(
                rows["mesh"][i + 1]["interface_facets"],
                rows["mesh"][i]["interface_facets"],
            )
        )
        for i in range(2)
    )
    penalty_changes = [
        compare_samples(
            rows["penalty"][i]["samples"], rows["penalty"][i + 1]["samples"], scales
        )
        for i in range(2)
    ]
    compliance = p.left_length_m / p.left_young_pa + p.right_length_m / p.right_young_pa
    for row in rows["penalty"]:
        # The hard-contact reference ignores spring compliance; it is NOT a solved mesh.
        row["analytical_compliance_fraction"] = 1 / (
            1 + row["penalty_pa_per_m"] * compliance
        )
        closed = [
            (s, max(s["approach_m"] - p.initial_gap_m, 0))
            for s in row["samples"]
            if s["approach_m"] > p.initial_gap_m
        ]
        row["measured_penetration_fraction"] = max(
            max(-s["gap_m"], 0) / d for s, d in closed
        )
        hard_forces = [p.width_m * p.height_m * d / compliance for s, d in closed]
        row["hard_contact_force_deficit_fraction"] = max(
            abs(1 - s["force_n"] / force) for (s, d), force in zip(closed, hard_forces)
        )
    mesh_met = (
        refinement_realized
        and max(mesh_changes[-1].values()) <= plan.mesh_relative_limit
    )
    final = rows["penalty"][-1]
    # Penalty gap/force/energy changes are reported; the tail check excludes
    # penalty energy since that energy intentionally vanishes as stiffness grows.
    tail = max(v for k, v in penalty_changes[-1].items() if k != "penalty_energy_j")
    penalty_met = (
        max(
            tail,
            final["measured_penetration_fraction"],
            final["hard_contact_force_deficit_fraction"],
        )
        <= plan.penalty_relative_limit
    )
    return dict(
        mesh=rows["mesh"],
        penalty=rows["penalty"],
        scales=scales,
        mesh_changes=mesh_changes,
        penalty_changes=penalty_changes,
        refinement_realized=refinement_realized,
        mesh_criteria_met=bool(mesh_met),
        penalty_criteria_met=bool(penalty_met),
        criteria_met=bool(mesh_met and penalty_met),
        scope="Sensitivity of the qualified uniform-pressure contact case. No extrapolation, GCI, or general contact mesh-independence claim.",
    )


def run_contact_study(plan, root="runs", *, executable=None, cancel_event=None):
    plan = ContactStudy.model_validate(
        plan.model_dump() if isinstance(plan, ContactStudy) else plan
    )
    if cancel_event is not None and cancel_event.is_set():
        raise CaseError("Contact study cancelled before execution.")
    folder = new_run(plan, root, "contact-study")
    report = dict(
        schema_version="1.0",
        kind="contact_sensitivity_run",
        request_sha256=case_digest(plan),
        status="failed",
        passed=False,
        records=dict(mesh=[], penalty=[]),
    )
    try:
        finest = None
        for series in ("mesh", "penalty"):
            for level in range(3):
                if cancel_event is not None and cancel_event.is_set():
                    raise CaseError("Contact study cancelled between native runs.")
                if series == "penalty" and level == 1:
                    report["records"][series].append(report["records"]["mesh"][2])
                    continue
                recipe = plan.recipe_at(series, level)
                if series == "mesh":
                    request = prepare_contact(
                        recipe, folder / "meshes", cancel_event=cancel_event
                    )
                    finest = request
                else:
                    request = ContactRequest(
                        recipe=recipe, left=finest.left, right=finest.right
                    )
                path = solve_contact(
                    request,
                    folder / "solves",
                    executable=executable,
                    cancel_event=cancel_event,
                )
                report["records"][series].append(path.relative_to(folder).as_posix())
                check_study_budget(folder)
        report["results"] = derive_study(folder, plan, report)
        report["passed"] = report["results"]["criteria_met"]
        report["status"] = "criteria_met" if report["passed"] else "criteria_not_met"
        return folder
    except Exception as exc:
        report["error"] = str(exc)
        if cancel_event is not None and cancel_event.is_set():
            report["status"] = "cancelled"
        raise NativeCheckError(str(exc), folder) from exc
    finally:
        seal_study(folder, report)


def read_contact_study(directory, *, expected_report=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular contact study archive.")
    report = _json(_bytes(root / "run.json", 512 * 1024), "contact study report")
    if (
        report.get("schema_version") != "1.0"
        or report.get("kind") != "contact_sensitivity_run"
        or report.get("status") not in ("criteria_met", "criteria_not_met")
        or "error" in report
        or report.get("linked_artifacts") != []
        or report.get("oversize_artifacts") != []
    ):
        raise CaseError("Only complete contact studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError("Contact study changed since review; reopen it.")
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or not 1 <= len(files) <= 2000
        or "request.json" not in files
        or "run.json" in files
    ):
        raise CaseError("Invalid contact study inventory.")
    total = 0
    for name, digest in files.items():
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Contact study checksum/size mismatch.")
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked contact study artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Unlisted or missing contact study artifact.")
    plan = ContactStudy.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(plan):
        raise CaseError("Contact study request/report mismatch.")
    result = derive_study(root, plan, report)
    if (
        not _same(report.get("results"), result, absolute=1e-12)
        or report.get("passed") is not result["criteria_met"]
        or report["status"]
        != ("criteria_met" if result["criteria_met"] else "criteria_not_met")
    ):
        raise CaseError(
            "Contact study comparisons do not reproduce from checked native runs."
        )
    return dict(directory=root, request=plan, report=report, results=result)


class ContactStudyReview:
    def __init__(self, directory):
        self.loaded = read_contact_study(directory)

    def fresh(self):
        return read_contact_study(
            self.loaded["directory"], expected_report=self.loaded["report"]
        )

    def child(self, series, level):
        loaded = self.fresh()
        if (
            series not in ("mesh", "penalty")
            or type(level) is not int
            or not 0 <= level < 3
        ):
            raise CaseError("Invalid contact study selection.")
        return _path(loaded["directory"], loaded["report"]["records"][series][level])

    def export_csv(self, path):
        loaded = self.fresh()
        path = Path(_outside(loaded["directory"], path))
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "study_sha256",
                    "criteria_met",
                    "series",
                    "level",
                    "run_directory",
                    "elements",
                    "penalty_pa_per_m",
                    "target",
                    "approach_m",
                    "state",
                    "force_n",
                    "pressure_pa",
                    "gap_m",
                    "strain_energy_j",
                    "penalty_energy_j",
                ]
            )
            for series in ("mesh", "penalty"):
                for row in loaded["results"][series]:
                    for s in row["samples"]:
                        writer.writerow(
                            [
                                case_digest(loaded["request"]),
                                loaded["results"]["criteria_met"],
                                series,
                                row["level"],
                                row["run_directory"],
                                row["elements"],
                                row["penalty_pa_per_m"],
                                *[
                                    s[k]
                                    for k in (
                                        "target",
                                        "approach_m",
                                        "state",
                                        "force_n",
                                        "pressure_pa",
                                        "gap_m",
                                        "strain_energy_j",
                                        "penalty_energy_j",
                                    )
                                ],
                            ]
                        )
        return path
