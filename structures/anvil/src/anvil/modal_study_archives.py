"""Replay native children and rederive modal tracking before review/export."""

import csv
import hashlib
import json
import re
import shutil
from pathlib import Path
from uuid import uuid4
from .beam_archives import _bytes, _json, _same
from .models import CaseError
from .io import case_digest
from .mystran_native import MAX_WORK_BYTES
from .eigen_archives import read_eigen_run, _outside
from .nonlinear_study_archives import _path, read_study_mesh
from .modal_studies import ModalStudyRequest, study_solve_request
from .modal_tracking import frequency_clusters, compare_modes


def derive_modal_study(root, request, report, *, cancel_event=None):
    records = report.get("records")
    if not isinstance(records, list) or len(records) != request.mesh_levels:
        raise CaseError("Incomplete modal study series.")
    paths, executables, levels, transitions = set(), set(), [], []
    previous, groups, initial_resolved = None, None, True
    for level, record in enumerate(records):
        if not isinstance(record, dict) or record.keys() != {
            "mesh_directory",
            "run_directory",
        }:
            raise CaseError("Invalid modal study child record.")
        mesh_name, run_name = record["mesh_directory"], record["run_directory"]
        if (
            not isinstance(mesh_name, str)
            or not isinstance(run_name, str)
            or not re.fullmatch(r"solves/eigen-[A-Za-z0-9_.-]+", run_name)
            or mesh_name in paths
            or run_name in paths
        ):
            raise CaseError("Modal study children must be distinct regular archives.")
        paths.update((mesh_name, run_name))
        geometry = request.geometry_at(level)
        mesh = read_study_mesh(root, mesh_name, geometry)
        loaded = read_eigen_run(_path(root, run_name))
        if case_digest(loaded["request"]) != case_digest(
            study_solve_request(request, mesh)
        ):
            raise CaseError(
                "Modal study child differs in mesh, material, supports, density or solve controls."
            )
        executables.add(loaded["report"]["executable_sha256"])
        frequencies = [m["frequency_hz"] for m in loaded["result"]["modes"]]
        if previous is None:
            clusters = frequency_clusters(frequencies, request.cluster_relative_gap)
            groups = [g for g in clusters if g[0] < request.modes]
            initial_resolved = (
                all(g[-1] < request.modes for g in groups)
                and groups[-1] != clusters[-1]
            )
        else:
            if initial_resolved and groups:
                comparison = compare_modes(
                    previous, loaded, groups, request, cancel_event=cancel_event
                )
                groups = comparison.pop("next_groups")
            else:
                comparison = dict(
                    groups=[],
                    assignment_margin=0.0,
                    tracking_resolved=False,
                    within_tolerance=False,
                    reason="Requested cutoff splits a cluster or an earlier match is unresolved; increase tracked/guard modes.",
                )
            refined = len(mesh.tetrahedra) > levels[-1]["elements"]
            comparison.update(
                previous_level=level,
                current_level=level + 1,
                resolution_increased=refined,
            )
            transitions.append(comparison)
        levels.append(
            dict(
                level=level + 1,
                mesh_directory=mesh_name,
                run_directory=run_name,
                request_sha256=case_digest(loaded["request"]),
                nodes=len(mesh.nodes),
                elements=len(mesh.tetrahedra),
                mesh_size_m=geometry.mesh_size_m,
                frequency_hz=frequencies,
                participation=loaded["participation"],
            )
        )
        previous = loaded
    if len(executables) != 1:
        raise CaseError("All modal study children must use the same native executable.")
    tracking_resolved = initial_resolved and all(
        t["tracking_resolved"] for t in transitions
    )
    met = (
        tracking_resolved
        and all(t["resolution_increased"] for t in transitions)
        and all(t["within_tolerance"] for t in transitions[-2:])
    )
    return dict(
        levels=levels,
        transitions=transitions,
        tracking_resolved=tracking_resolved,
        criteria_met=bool(met),
        unique_native_solves=len(levels),
        warnings=[
            "Generated box, xmin fully clamped, unloaded homogeneous elastic C3D10 solids only.",
            "Coarse shapes are quadratically interpolated at fine nodes; the fine native M_ff weights every comparison.",
            "Single modes use weighted MAC. Clusters use the smallest squared principal-angle cosine; individual identities within clusters are not assigned.",
            "Guard modes close the tracked frequency band. Weak, ambiguous or incomplete matches cannot meet the criteria.",
            "The last two frequency-spectrum and combined effective-mass-fraction changes must meet the requested limits, with more elements at every level.",
            "Mesh sensitivity and captured free-DOF mass are diagnostics, not a general error bound or forced-response qualification.",
        ],
    )


def read_modal_study(directory, *, expected_report=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular modal study archive.")
    root = root.resolve()
    report = _json(_bytes(root / "run.json", 512 * 1024), "modal study run.json")
    if (
        report.get("schema_version") != "1.0"
        or report.get("kind") != "modal_study_run"
        or report.get("completed") is not True
        or report.get("status") not in {"criteria_met", "criteria_not_met"}
        or report.get("oversize_artifacts") != []
        or report.get("linked_artifacts") != []
        or "error" in report
    ):
        raise CaseError("Only complete modal sensitivity studies can be reviewed.")
    if expected_report is not None and report != expected_report:
        raise CaseError(
            "Modal study changed since review; reopen before export or child review."
        )
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or not 1 <= len(files) <= 2000
        or "request.json" not in files
        or "run.json" in files
    ):
        raise CaseError("Invalid modal study inventory.")
    total = 0
    for name, digest in files.items():
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Modal study checksum/size mismatch.")
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked modal study artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Modal study inventory does not cover its artifacts.")
    request = ModalStudyRequest.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(request):
        raise CaseError("Modal study request/report mismatch.")
    results = derive_modal_study(root, request, report)
    status = "criteria_met" if results["criteria_met"] else "criteria_not_met"
    if (
        not _same(results, report.get("results"), absolute=1e-10)
        or report.get("passed") is not results["criteria_met"]
        or report["status"] != status
    ):
        raise CaseError(
            "Modal study comparisons do not reproduce from checked child runs."
        )
    return dict(directory=root, request=request, report=report, results=results)


def export_modal_study_csv(directory, output, *, expected_report=None):
    loaded = read_modal_study(directory, expected_report=expected_report)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".modal-csv-" + uuid4().hex)
    stage.mkdir()
    try:
        with (stage / "tracking.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "previous_level",
                    "current_level",
                    "track",
                    "kind",
                    "previous_modes",
                    "current_modes",
                    "minimum_correlation",
                    "assignment_margin",
                    "tracking_resolved",
                    "resolution_increased",
                    "frequency_relative_change",
                    "mass_fraction_absolute_change",
                    "within_tolerance",
                ]
            )
            for t in loaded["results"]["transitions"]:
                for g in t["groups"]:
                    writer.writerow(
                        [
                            t["previous_level"],
                            t["current_level"],
                            g["track"],
                            g["kind"],
                            " ".join(map(str, g["previous_modes"])),
                            " ".join(map(str, g["current_modes"])),
                            g["minimum_correlation"],
                            t["assignment_margin"],
                            t["tracking_resolved"],
                            t["resolution_increased"],
                            g["frequency_relative_change"],
                            g["effective_fraction_absolute_change"],
                            g["within_tolerance"],
                        ]
                    )
        with (stage / "participation.csv").open(
            "w", newline="", encoding="utf-8"
        ) as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "level",
                    "mode",
                    "frequency_hz",
                    "axis",
                    "physical_mesh_mass_kg",
                    "reference_mass_kg",
                    "participation_sqrt_kg",
                    "effective_mass_kg",
                    "effective_mass_fraction",
                    "cumulative_mass_fraction",
                ]
            )
            for level in loaded["results"]["levels"]:
                p = level["participation"]
                for m in p["modes"]:
                    for i, axis in enumerate("XYZ"):
                        writer.writerow(
                            [
                                level["level"],
                                m["mode"],
                                m["frequency_hz"],
                                axis,
                                p["physical_mesh_mass_kg"],
                                p["reference_mass_kg"][i],
                                *[
                                    m[key][i]
                                    for key in (
                                        "participation_sqrt_kg",
                                        "effective_mass_kg",
                                        "effective_mass_fraction",
                                        "cumulative_mass_fraction",
                                    )
                                ],
                            ]
                        )
        (stage / "manifest.json").write_text(
            json.dumps(
                dict(
                    kind="modal_study_csv",
                    request=loaded["request"].model_dump(mode="json"),
                    results=loaded["results"],
                ),
                indent=2,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )
        dest = parent / ("modal-study-csv-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)
