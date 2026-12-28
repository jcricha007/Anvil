"""Replay every study child and recompute comparisons before review or export."""

import csv
import hashlib
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from uuid import uuid4
import numpy as np
from .beam_archives import _bytes, _json, _same
from .models import CaseError
from .io import case_digest
from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES, _hash
from .solids import SolidGeometry, SolidMesh
from .nonlinear_archives import read_nonlinear_run, _outside
from .nonlinear_studies import (
    NonlinearStudyRequest, study_solve_request, study_sample, compare_series, mesh_metrics,
)


def check_study_budget(folder):
    sizes = [p.stat().st_size for p in folder.rglob("*") if p.is_file()]
    if len(sizes) > 2000 or any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > MAX_WORK_BYTES:
        raise CaseError("Nonlinear study exceeds the aggregate artifact budget.")


def seal_study(folder, report):
    files = [p for p in sorted(folder.rglob("*")) if p != folder / "run.json"]
    report["linked_artifacts"] = [p.relative_to(folder).as_posix() for p in files if p.is_symlink()]
    regular = [p for p in files if p.is_file() and not p.is_symlink()]
    report["oversize_artifacts"] = [p.relative_to(folder).as_posix() for p in regular if p.stat().st_size > MAX_FILE_BYTES]
    # Child run.json files are included; only the root report is excluded.
    report["files"] = {p.relative_to(folder).as_posix(): _hash(p) for p in regular if p.stat().st_size <= MAX_FILE_BYTES}
    (folder / "run.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _path(root, name):
    if not isinstance(name, str):
        raise CaseError("Invalid nonlinear study artifact path.")
    parts = PurePosixPath(name).parts
    if (not 1 <= len(parts) <= 5 or name != "/".join(parts)
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)):
        raise CaseError("Unsafe nonlinear study artifact path.")
    path = root
    for part in parts:
        path /= part
        if path.is_symlink():
            raise CaseError("Linked nonlinear study artifact.")
    return path


def read_study_mesh(root, name, geometry):
    if not isinstance(name, str) or not re.fullmatch(r"meshes/solid-mesh-[A-Za-z0-9_.-]+", name):
        raise CaseError("Invalid study mesh directory.")
    folder = _path(root, name)
    requested = SolidGeometry.model_validate_json(_bytes(folder / "request.json"))
    mesh = SolidMesh.model_validate_json(_bytes(folder / "mesh.json"))
    report = _json(_bytes(folder / "run.json", 128 * 1024), "mesh run.json")
    if (requested != geometry or not geometry.matches_provenance(mesh.provenance.get("geometry"))
            or mesh.provenance.get("gmsh_version") != "4.15.2"
            or report.get("kind") != "solid_mesh" or report.get("passed") is not True
            or report.get("oversize_artifacts") != []
            or report.get("nodes") != len(mesh.nodes) or report.get("elements") != len(mesh.tetrahedra)
            or report.get("provenance") != mesh.provenance):
        raise CaseError("Study mesh provenance does not match the requested geometry.")
    x = np.array(mesh.nodes)
    tol = max(geometry.length_m, geometry.width_m, geometry.height_m, geometry.radius_m) * 1e-7
    if abs(x[:, 0].min()) > tol or abs(x[:, 0].max() - geometry.length_m) > tol:
        raise CaseError("Study mesh does not span the requested length.")
    for region, position in (("xmin", 0), ("xmax", geometry.length_m)):
        if np.max(abs(x[mesh.region_nodes(region), 0] - position)) > tol:
            raise CaseError("Study end-face region does not match the physical end plane.")
    if geometry.shape == "box":
        if (np.max(abs(x.min(axis=0))) > tol
                or np.max(abs(x.max(axis=0) - [geometry.length_m, geometry.width_m, geometry.height_m])) > tol):
            raise CaseError("Study box dimensions differ from the requested geometry.")
        volume = geometry.length_m * geometry.width_m * geometry.height_m
    else:
        if np.max(np.linalg.norm(x[:, 1:], axis=1)) > geometry.radius_m + tol:
            raise CaseError("Study cylinder nodes exceed the requested radius.")
        volume = np.pi * geometry.radius_m ** 2 * geometry.length_m
    measured = mesh_metrics(mesh)["mesh_volume_m3"]
    if abs(measured / volume - 1) > 0.02:
        raise CaseError("Study mesh volume differs from analytical geometry by more than 2%.")
    return mesh


def derive_study(root, request, report):
    mesh_records, increment_records = report.get("mesh_records"), report.get("increment_records")
    if (not isinstance(mesh_records, list) or len(mesh_records) != request.mesh_levels
            or not isinstance(increment_records, list) or len(increment_records) != len(request.increment_caps)):
        raise CaseError("Incomplete nonlinear study series.")
    for record in mesh_records:
        if not isinstance(record, dict) or record.keys() != {"mesh_directory", "run_directory"}:
            raise CaseError("Invalid mesh study record.")
    for record in increment_records:
        if not isinstance(record, dict) or record.keys() != {"run_directory"}:
            raise CaseError("Invalid increment study record.")
    meshes = [record["mesh_directory"] for record in mesh_records]
    if any(not isinstance(name, str) for name in meshes) or len(set(meshes)) != len(meshes):
        raise CaseError("Study mesh directories must be distinct.")
    runs = [record["run_directory"] for record in mesh_records + increment_records]
    if (any(not isinstance(name, str) or not re.fullmatch(r"solves/nonlinear-[A-Za-z0-9_.-]+", name) for name in runs)
            or len(set(runs[:-1])) != len(runs) - 1 or runs[-1] != runs[request.mesh_levels - 1]):
        raise CaseError("Study child runs must be distinct except the shared finest reference.")
    cache, executables, mesh_rows, increment_rows = {}, set(), [], []

    def sample(mesh, geometry, cap, run_name, mesh_name):
        expected = study_solve_request(request, mesh, cap)
        expected_digest = case_digest(expected)
        if run_name not in cache:
            loaded = read_nonlinear_run(_path(root, run_name))
            if case_digest(loaded["request"]) != expected_digest:
                raise CaseError("Study child request differs in geometry, material, loads, supports or increment controls.")
            cache[run_name] = study_sample(request, loaded)
        row = cache[run_name]
        if row["request_sha256"] != expected_digest:
            raise CaseError("Study child request differs in geometry, material, loads, supports or increment controls.")
        executables.add(row["executable_sha256"])
        return dict(row, mesh_size_m=geometry.mesh_size_m, increment_cap=cap,
                    mesh_directory=mesh_name, run_directory=run_name)

    for level, record in enumerate(mesh_records):
        geometry = request.geometry_at(level)
        mesh = read_study_mesh(root, record["mesh_directory"], geometry)
        mesh_rows.append(sample(mesh, geometry, request.increment_caps[-1], record["run_directory"], record["mesh_directory"]))
    # Same finest mesh, material and loading for all increment comparisons.
    for cap, record in zip(request.increment_caps, increment_records):
        increment_rows.append(sample(mesh, geometry, cap, record["run_directory"], meshes[-1]))
    if len(executables) != 1:
        raise CaseError("A study must use the same native executable for every solve.")
    mesh_series = compare_series(request, mesh_rows, "mesh")
    increment_series = compare_series(request, increment_rows, "increment")
    return dict(
        monitor="Signed load-weighted end displacement at final full load [m]",
        monitor_axis="x" if request.mode == "tension" else "z",
        mesh=mesh_series, increment=increment_series,
        criteria_met=mesh_series["criteria_met"] and increment_series["criteria_met"],
        unique_native_solves=len(cache),
        warnings=[
            "Sensitivity of one end-displacement monitor is not an error bound or general convergence certification.",
            "Stress/plastic-strain maxima and det(F) are diagnostics; they do not determine the displacement tolerance status.",
            "Only final full-load states are compared; intermediate paths and local material histories may still differ.",
            "Two final successive changes must meet abs_tol + rel_tol * max(abs(previous), abs(current)).",
            "Mesh comparisons require more elements; increment comparisons require a lower maximum accepted increment.",
            "Generated box/cylinder presets only. Arbitrary CAD, custom assignments, contact and instability remain outside this study scope.",
        ],
    )


def read_nonlinear_study(directory):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular nonlinear study archive.")
    root = root.resolve()
    report = _json(_bytes(root / "run.json", 512 * 1024), "study run.json")
    if (report.get("schema_version") != "1.0" or report.get("kind") != "nonlinear_study_run"
            or report.get("completed") is not True or report.get("status") not in {"criteria_met", "criteria_not_met"}
            or report.get("oversize_artifacts") != [] or report.get("linked_artifacts") != [] or "error" in report):
        raise CaseError("Only complete nonlinear sensitivity studies can be reviewed.")
    files = report.get("files")
    if not isinstance(files, dict) or not 1 <= len(files) <= 2000 or "request.json" not in files or "run.json" in files:
        raise CaseError("Invalid nonlinear study inventory.")
    total = 0
    for name, digest in files.items():
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Nonlinear study checksum/size mismatch.")
    request = NonlinearStudyRequest.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(request):
        raise CaseError("Nonlinear study request/report mismatch.")
    # Requiring all descendants protects child run manifests as well as native files.
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked nonlinear study artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Nonlinear study inventory does not cover its artifacts.")
    results = derive_study(root, request, report)
    expected_status = "criteria_met" if results["criteria_met"] else "criteria_not_met"
    if (not _same(report.get("results"), results) or report.get("passed") is not results["criteria_met"]
            or report["status"] != expected_status):
        raise CaseError("Nonlinear study comparisons do not reproduce from checked child runs.")
    return dict(directory=root, request=request, report=report, results=results)


def checked_study_snapshot(directory, expected_report=None):
    loaded = read_nonlinear_study(directory)
    if expected_report is not None and loaded["report"] != expected_report:
        raise CaseError("Study archive changed since review; reopen before export or child review.")
    return loaded


def export_nonlinear_study_csv(directory, output, *, expected_report=None):
    loaded = checked_study_snapshot(directory, expected_report)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".nonlinear-study-csv-" + uuid4().hex)
    stage.mkdir()
    try:
        for kind in ("mesh", "increment"):
            rows = loaded["results"][kind]["levels"]
            with (stage / (kind + ".csv")).open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        (stage / "manifest.json").write_text(json.dumps(dict(
            kind="nonlinear_study_csv", request_sha256=case_digest(loaded["request"]),
            criteria_met=loaded["results"]["criteria_met"], warnings=loaded["results"]["warnings"],
        ), indent=2) + "\n", encoding="utf-8")
        destination = parent / ("nonlinear-study-csv-" + uuid4().hex[:12])
        stage.rename(destination)
        return destination
    finally:
        if stage.exists():
            shutil.rmtree(stage)
