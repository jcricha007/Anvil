"""Reproducible nonlinear archives and increment-specific SI exports."""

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
from .solid_nonlinear import (
    SolidNonlinearRequest,
    render_nonlinear_deck,
    NONLINEAR_TOLERANCE,
    matches_dead_force_deck,
)
from .nonlinear_results import nonlinear_result
from .io import case_digest
from .mystran_native import MAX_WORK_BYTES


def _outside(source, output):
    src, target = Path(source).resolve(), Path(output).resolve()
    if target == src or src in target.parents:
        raise CaseError("Export outside the immutable nonlinear run.")
    return target


def read_nonlinear_run(directory):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular nonlinear archive.")
    report = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    expected = dict(
        schema_version="1.0",
        kind="solid_nonlinear_run",
        backend="calculix",
        backend_version="2.23",
        tolerance_relative=NONLINEAR_TOLERANCE,
        native_solver_executed=True,
        native_solver_completed=True,
        passed=True,
        status="equilibrium_checks_passed",
        oversize_artifacts=[],
    )
    if (
        any(report.get(k) != v for k, v in expected.items())
        or "error" in report
        or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only completed checked CalculiX 2.23 nonlinear archives can be reviewed."
        )
    files = report.get("files")
    required = {
        "request.json",
        "result.json",
        "native/model.inp",
        "native/model.dat",
        "native/model.sta",
        "native/model.cvg",
        "native/solve.stdout.log",
        "native/version.stdout.log",
    }
    if not isinstance(files, dict) or not required <= files.keys() or len(files) > 80:
        raise CaseError("Incomplete nonlinear inventory.")
    total = 0
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            not 1 <= len(parts) <= 2
            or name != "/".join(parts)
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
        ):
            raise CaseError("Unsafe nonlinear archive path.")
        p = root
        for part in parts:
            p /= part
            if p.is_symlink():
                raise CaseError("Linked nonlinear artifact.")
        data = _bytes(p)
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Nonlinear archive checksum/size mismatch.")
    r = SolidNonlinearRequest.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(r) or not matches_dead_force_deck(
        r.case, render_nonlinear_deck(r).encode("ascii"), _bytes(root / "native/model.inp")
    ):
        raise CaseError("Nonlinear request/deck/report mismatch.")
    log = _bytes(root / "native/solve.stdout.log").decode("ascii")
    if (
        "Job finished" not in log
        or "*ERROR" in log.upper()
        or not re.search(
            r"\bVersion\s+2\.23\b",
            _bytes(root / "native/version.stdout.log").decode("ascii"),
        )
    ):
        raise CaseError("Incomplete native nonlinear execution.")
    result = nonlinear_result(r, root / "native")
    if (
        not result["passed"]
        or not _same(
            _json(_bytes(root / "result.json"), "result.json"), result, absolute=1e-12
        )
        or not _same(report.get("checks"), result["checks"], absolute=1e-12)
        or not _same(
            report.get("convergence_history"),
            result["convergence_history"],
            absolute=1e-12,
        )
    ):
        raise CaseError("Nonlinear fields/checks do not reproduce from native output.")
    return dict(directory=root, report=report, request=r, case=r.case, result=result)


def copy_nonlinear_run(directory, output):
    loaded = read_nonlinear_run(directory)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".nonlinear-stage-" + uuid4().hex)
    stage.mkdir()
    try:
        for name in ["run.json", *loaded["report"]["files"]]:
            p = stage / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_bytes(loaded["directory"] / name))
        read_nonlinear_run(stage)
        dest = parent / ("nonlinear-copy-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def _review_snapshot(loaded, expected_report):
    if expected_report is not None and loaded["report"] != expected_report:
        raise CaseError("Nonlinear archive changed since review; reopen before export.")


def export_nonlinear_csv(directory, output, *, expected_report=None):
    loaded = read_nonlinear_run(directory)
    _review_snapshot(loaded, expected_report)
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".nonlinear-csv-" + uuid4().hex)
    stage.mkdir()
    try:

        def write(name, header, rows):
            with (stage / name).open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(header)
                w.writerows(rows)

        frames = loaded["result"]["frames"]
        write(
            "increments.csv",
            [
                "increment",
                "load_factor",
                "attempt",
                "iterations",
                "max_displacement_m",
                "max_ip_von_mises_pa",
                "max_equivalent_plastic_strain",
            ],
            (
                [
                    f["increment"],
                    f["load_factor"],
                    f["attempt"],
                    f["iterations"],
                    np.linalg.norm(f["displacement_m"], axis=1).max(),
                    np.max(f["ip_von_mises_pa"]),
                    np.max(f["ip_equivalent_plastic_strain"]),
                ]
                for f in frames
            ),
        )
        write(
            "nodes.csv",
            [
                "increment",
                "load_factor",
                "node_zero_based",
                "x_m",
                "y_m",
                "z_m",
                "ux_m",
                "uy_m",
                "uz_m",
                "reaction_x_n",
                "reaction_y_n",
                "reaction_z_n",
            ],
            (
                [f["increment"], f["load_factor"], i, *xyz, *u, *v]
                for f in frames
                for i, (xyz, u, v) in enumerate(
                    zip(loaded["case"].mesh.nodes, f["displacement_m"], f["reaction_n"])
                )
            ),
        )
        write(
            "integration_points.csv",
            [
                "increment",
                "load_factor",
                "element_zero_based",
                "gauss_point_one_based",
                "sxx_pa",
                "syy_pa",
                "szz_pa",
                "sxy_pa",
                "syz_pa",
                "szx_pa",
                "von_mises_pa",
                "equivalent_plastic_strain",
            ],
            (
                [
                    f["increment"],
                    f["load_factor"],
                    e,
                    q + 1,
                    *s,
                    f["ip_von_mises_pa"][e][q],
                    f["ip_equivalent_plastic_strain"][e][q],
                ]
                for f in frames
                for e, points in enumerate(f["ip_stress_pa"])
                for q, s in enumerate(points)
            ),
        )
        (stage / "manifest.json").write_text(
            json.dumps(
                dict(
                    kind="nonlinear_csv",
                    request_sha256=case_digest(loaded["request"]),
                    warnings=loaded["result"]["warnings"],
                ),
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        dest = parent / ("nonlinear-csv-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def nonlinear_grid(loaded, increment=None):
    from .solid_viewer import solid_grid

    frames = loaded["result"]["frames"]
    if increment is None:
        increment = len(frames)
    if (
        isinstance(increment, bool)
        or not isinstance(increment, int)
        or not 1 <= increment <= len(frames)
    ):
        raise CaseError("Choose an accepted increment (one-based).")
    f = frames[increment - 1]
    grid = solid_grid(loaded["case"])
    u = np.asarray(f["displacement_m"])
    grid["displacement_m"] = u
    grid["displacement_magnitude_m"] = np.linalg.norm(u, axis=1)
    grid["reaction_n"] = np.asarray(f["reaction_n"])
    # Retain the four unaveraged IP values as cell components; no invented nodal stresses.
    for key in ["ip_von_mises_pa", "ip_equivalent_plastic_strain"]:
        grid.cell_data[key] = np.asarray(f[key])
    grid.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"] = np.asarray(
        f["ip_stress_pa"]
    ).reshape(grid.n_cells, 24)
    grid.field_data["load_factor"] = [f["load_factor"]]
    grid.field_data["increment"] = [increment]
    return grid


def export_nonlinear_vtu(directory, output, *, increment=None, expected_report=None):
    loaded = read_nonlinear_run(directory)
    _review_snapshot(loaded, expected_report)
    p = _outside(directory, output)
    if p.suffix.lower() != ".vtu" or p.exists():
        raise CaseError("Choose a new .vtu path.")
    grid = nonlinear_grid(loaded, increment)
    p.parent.mkdir(parents=True, exist_ok=True)
    stage = p.with_name(".nonlinear-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.rename(p)
    finally:
        stage.unlink(missing_ok=True)
    return p
