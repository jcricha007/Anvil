"""Immutable eigenanalysis replay and normalized CSV/VTU export."""

import csv
import hashlib
import json
import re
import shutil
from pathlib import Path, PurePosixPath
from uuid import uuid4
import numpy as np
from .models import CaseError
from .beam_archives import _bytes, _json, _same
from .solid_eigen import (
    SolidEigenRequest,
    render_eigen_deck,
    EIGEN_TOLERANCE,
    BACKWARD_TOLERANCE,
)
from .io import case_digest
from .mystran_native import MAX_WORK_BYTES


def read_eigen_run(directory):
    from .eigen_results import eigen_result

    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular eigenanalysis archive.")
    report = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    if report.get("kind") == "prestressed_modal_run":
        from .prestressed_archives import read_prestressed_run

        return read_prestressed_run(root)
    expected = dict(
        schema_version="1.0",
        kind="solid_eigen_run",
        backend="calculix",
        backend_version="2.23",
        tolerance_relative=EIGEN_TOLERANCE,
        backward_tolerance=BACKWARD_TOLERANCE,
        native_solver_executed=True,
        native_solver_completed=True,
        passed=True,
        status="eigen_checks_passed",
        oversize_artifacts=[],
    )
    if (
        any(report.get(k) != v for k, v in expected.items())
        or "error" in report
        or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only complete checked CalculiX 2.23 eigenanalysis archives can be opened."
        )
    r = SolidEigenRequest.model_validate_json(_bytes(root / "request.json"))
    if (
        report.get("request_sha256") != case_digest(r)
        or report.get("analysis") != r.analysis
    ):
        raise CaseError("Eigenanalysis request/report mismatch.")
    required = {
        "request.json",
        "result.json",
        "native/model.dat",
        "native/model.frd",
        "matrices/model.sti",
        "matrices/model.dof",
        "matrices/model.mas" if r.analysis == "modal" else "matrices/model.str",
    }
    for stage in ["native", "matrices"]:
        required.update(
            {
                stage + "/model.inp",
                stage + "/version.stdout.log",
                stage + "/solve.stdout.log",
            }
        )
    if r.analysis == "buckling":
        preload = report.get("preload_directory", "")
        if not isinstance(preload, str) or not re.fullmatch(
            r"preload/solid-[A-Za-z0-9_.-]+", preload
        ):
            raise CaseError("Invalid reference archive path.")
        required.add(preload + "/run.json")
    files = report.get("files")
    if not isinstance(files, dict) or not required <= files.keys() or len(files) > 160:
        raise CaseError("Incomplete eigenanalysis inventory.")
    size = 0
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            not 1 <= len(parts) <= 5
            or name != "/".join(parts)
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
        ):
            raise CaseError("Unsafe eigenanalysis path.")
        p = root
        for part in parts:
            p /= part
            if p.is_symlink():
                raise CaseError("Linked eigenanalysis artifact.")
        data = _bytes(p)
        size += len(data)
        if size > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Eigenanalysis checksum/size mismatch.")
    for stage, flag in [("native", False), ("matrices", True)]:
        if _bytes(root / stage / "model.inp") != render_eigen_deck(
            r, matrices=flag
        ).encode("ascii"):
            raise CaseError("Eigenanalysis request/deck mismatch.")
        log = _bytes(root / stage / "solve.stdout.log").decode("ascii")
        if (
            "Job finished" not in log
            or "*ERROR" in log.upper()
            or not re.search(
                r"\bVersion\s+2\.23\b",
                _bytes(root / stage / "version.stdout.log").decode("ascii"),
            )
        ):
            raise CaseError("Incomplete native eigenanalysis stage.")
    computed = eigen_result(r, root)
    if (
        not computed["passed"]
        or not _same(
            _json(_bytes(root / "result.json"), "result.json"), computed, absolute=1e-12
        )
        or not _same(report.get("checks"), computed["checks"], absolute=1e-12)
    ):
        raise CaseError(
            "Eigenanalysis fields/checks do not reproduce from native output."
        )
    participation = None
    if r.analysis == "modal":
        from .modal_participation import modal_participation

        participation = modal_participation(r, computed, root)
    return dict(directory=root, request=r, case=r.case, result=computed, report=report,
                participation=participation)


def _outside(source, output):
    src, target = Path(source).resolve(), Path(output).resolve()
    if target == src or src in target.parents:
        raise CaseError("Export outside the immutable eigenanalysis run.")
    return target


def copy_eigen_run(directory, output):
    loaded = read_eigen_run(directory)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".eigen-stage-" + uuid4().hex)
    stage.mkdir()
    try:
        for name in ["run.json", *loaded["report"]["files"]]:
            p = stage / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_bytes(loaded["directory"] / name))
        read_eigen_run(stage)
        dest = parent / ("eigen-copy-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def export_eigen_csv(directory, output):
    loaded = read_eigen_run(directory)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".eigen-csv-" + uuid4().hex)
    stage.mkdir()
    try:
        with (stage / "modes.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "mode",
                    "eigenvalue",
                    "frequency_hz",
                    "buckling_factor",
                    "backward_error",
                ]
            )
            for m in loaded["result"]["modes"]:
                w.writerow(
                    [
                        m[k]
                        for k in [
                            "mode",
                            "eigenvalue",
                            "frequency_hz",
                            "buckling_factor",
                            "backward_error",
                        ]
                    ]
                )
        with (stage / "shapes.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "mode",
                    "node_zero_based",
                    "x_m",
                    "y_m",
                    "z_m",
                    "normalized_x",
                    "normalized_y",
                    "normalized_z",
                ]
            )
            for m in loaded["result"]["modes"]:
                for i, (xyz, vector) in enumerate(
                    zip(loaded["case"].mesh.nodes, m["shape_unit_peak"])
                ):
                    w.writerow([m["mode"], i, *xyz, *vector])
        if loaded["participation"] is not None:
            from .modal_exports import write_participation_csv

            write_participation_csv(loaded["participation"], stage / "participation.csv")
            (stage / "participation.json").write_text(json.dumps(loaded["participation"], indent=2, allow_nan=False) + "\n", encoding="utf-8")
        if "preload" in loaded:
            frame = loaded["preload"]["result"]["frames"][-1]
            with (stage / "preload_nodes.csv").open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["node_zero_based", "x_reference_m", "y_reference_m", "z_reference_m",
                            "preload_ux_m", "preload_uy_m", "preload_uz_m", "reaction_x_n", "reaction_y_n", "reaction_z_n"])
                for i, (xyz, u, reaction) in enumerate(zip(loaded["case"].mesh.nodes, frame["displacement_m"], frame["reaction_n"])):
                    w.writerow([i, *xyz, *u, *reaction])
            (stage / "preload_checks.json").write_text(json.dumps(dict(
                preload_manifest_sha256=loaded["report"]["preload_manifest_sha256"],
                equilibrium_checks=loaded["preload"]["result"]["checks"],
                elastic_checks=loaded["result"]["preload_checks"],
                state_matches=loaded["result"]["state_matches"],
                tangent_checks=loaded["result"]["tangent_checks"],
            ), indent=2, allow_nan=False) + "\n", encoding="utf-8")
        (stage / "manifest.json").write_text(
            json.dumps(
                dict(
                    kind="eigen_csv",
                    request_sha256=loaded["result"]["request_sha256"],
                    shape_units="dimensionless",
                    warnings=loaded["result"]["warnings"],
                ),
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        dest = parent / ("eigen-csv-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def eigen_grid(loaded, mode=1):
    from .solid_viewer import solid_grid

    if (
        isinstance(mode, bool)
        or not isinstance(mode, int)
        or not 1 <= mode <= len(loaded["result"]["modes"])
    ):
        raise CaseError("Choose an existing eigenmode (one-based).")
    m = loaded["result"]["modes"][mode - 1]
    grid = solid_grid(loaded["case"])
    if "preload_displacement_m" in loaded["result"]:
        grid["reference_position_m"] = np.asarray(loaded["case"].mesh.nodes)
        grid["preload_displacement_m"] = np.asarray(loaded["result"]["preload_displacement_m"])
        grid.points = grid["reference_position_m"] + grid["preload_displacement_m"]
        grid.field_data["geometry_reference"] = ["physical preloaded equilibrium; modal amplitude excluded"]
        grid.field_data["preload_manifest_sha256"] = [loaded["report"]["preload_manifest_sha256"]]
    v = np.asarray(m["shape_unit_peak"])
    grid["normalized_mode_vector"] = v
    grid["normalized_mode_magnitude"] = np.linalg.norm(v, axis=1)
    for j, label in enumerate("xyz"):
        grid["normalized_mode_" + label] = v[:, j]
    if loaded.get("participation") is not None:
        p = loaded["participation"]
        row = p["modes"][mode - 1]
        grid["mass_normalized_mode_kg_minus_half"] = v / np.sqrt(row["unit_peak_generalized_mass_kg"])
        for key in ("participation_sqrt_kg", "effective_mass_kg", "effective_mass_fraction", "cumulative_mass_fraction"):
            grid.field_data[key] = [np.nan if v is None else v for v in row[key]]
        grid.field_data["active_translation_xyz"] = np.array(p["active_translation_xyz"], dtype=np.uint8)
        grid.field_data["free_dof_reference_mass_kg"] = p["reference_mass_kg"]
        grid.field_data["physical_mesh_mass_kg"] = [p["physical_mesh_mass_kg"]]
        grid.field_data["participation_convention"] = [p["convention"]]
    for key in ["mode", "eigenvalue", "frequency_hz", "buckling_factor"]:
        if m[key] is not None:
            grid.field_data[key] = [m[key]]
    return grid


def export_eigen_vtu(directory, output, *, mode=1):
    loaded = read_eigen_run(directory)
    p = _outside(directory, output)
    if p.suffix.lower() != ".vtu" or p.exists():
        raise CaseError("Choose a new .vtu path.")
    grid = eigen_grid(loaded, mode)
    p.parent.mkdir(parents=True, exist_ok=True)
    stage = p.with_name(".eigen-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.rename(p)
    finally:
        stage.unlink(missing_ok=True)
    return p
