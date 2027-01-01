"""Portable, bounded 3D archives. Reopen recomputes checks from native files."""

import hashlib, json, re, shutil
from pathlib import Path, PurePosixPath
from uuid import uuid4
import numpy as np
from .models import CaseError
from .solids import SolidCase
from .io import case_digest
from .beam_archives import _bytes, _json
from .mystran_native import MAX_WORK_BYTES


def read_solid_run(directory, *, checkpoint=None):
    from .calculix import render_solid_deck
    from .solid_results import solid_result

    check_result = (solid_result if checkpoint is None else
                    lambda case, raw: solid_result(case, raw, checkpoint=checkpoint))
    return _read_static_run(
        directory, case_type=SolidCase, render_deck=render_solid_deck,
        check_result=check_result,
        kind="solid_run", checkpoint=checkpoint)


def _read_static_run(directory, *, case_type, render_deck, check_result, kind,
                     compare_result=None, compare_deck=None, checkpoint=None):
    from .calculix import (
        read_native_solid,
        CHECK_TOLERANCE,
        CCX_VERSION,
        PYCCX_VERSION,
    )
    from .beam_archives import _same

    check = checkpoint or (lambda: None)
    check()
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Select a regular solid run directory.")
    report = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    if report.get("schema_version") != "1.0":
        raise CaseError("Unsupported solid archive schema.")
    expected = (
        kind,
        "calculix",
        CCX_VERSION,
        PYCCX_VERSION,
        CHECK_TOLERANCE,
        "physical_checks_passed",
        True,
        True,
        True,
    )
    actual = tuple(
        report.get(k)
        for k in [
            "kind",
            "backend",
            "backend_version",
            "pyccx_version",
            "tolerance_relative",
            "status",
            "passed",
            "native_solver_executed",
            "native_solver_completed",
        ]
    )
    if (
        actual != expected
        or report.get("oversize_artifacts") != []
        or "error" in report
        or not re.fullmatch("[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only complete physically checked CalculiX 2.23 runs can be reopened."
        )
    files = report.get("files")
    required = {
        "request.json",
        "result.json",
        "native-results.json",
        "native/model.inp",
        "native/model.frd",
        "native/model.dat",
        "native/version.stdout.log",
        "native/solve.stdout.log",
    }
    if not isinstance(files, dict) or not required <= files.keys() or len(files) > 64:
        raise CaseError("Incomplete solid archive inventory.")
    size = 0
    for name, digest in files.items():
        check()
        parts = PurePosixPath(name).parts
        if (
            name != "/".join(parts)
            or not 1 <= len(parts) <= 2
            or any(not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
            or not re.fullmatch("[0-9a-f]{64}", str(digest))
        ):
            raise CaseError("Unsafe solid archive path/hash.")
        p = root
        for part in parts:
            p = p / part
            if p.is_symlink():
                raise CaseError("Linked solid archive payload.")
        raw = _bytes(p)
        size += len(raw)
        if size > MAX_WORK_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise CaseError("Solid archive checksum/size mismatch.")
    check()
    case = case_type.model_validate_json(_bytes(root / "request.json"))
    native_deck = _bytes(root / "native/model.inp")
    expected_deck = render_deck(case).encode("ascii")
    deck_matches = (native_deck == expected_deck if compare_deck is None
                    else compare_deck(case, expected_deck, native_deck))
    if case_digest(case) != report.get("request_sha256") or not deck_matches:
        raise CaseError("Solid model/deck binding mismatch.")
    if not re.search(
        r"\bVersion\s+2\.23\b",
        _bytes(root / "native/version.stdout.log").decode("ascii"),
    ):
        raise CaseError("Solid native version mismatch.")
    log = _bytes(root / "native/solve.stdout.log").decode("ascii")
    if "Job finished" not in log or "*ERROR" in log.upper():
        raise CaseError("Incomplete native solve.")
    check()
    raw = (read_native_solid(case, root / "native", checkpoint=check)
           if checkpoint is not None else read_native_solid(case, root / "native"))
    stored_raw = _json(_bytes(root / "native-results.json"), "native-results.json")
    result = _json(_bytes(root / "result.json"), "result.json")
    check()
    computed = check_result(case, raw)
    same_result = (_same(computed, result, absolute=1e-12) if compare_result is None
                   else compare_result(case, raw, computed, result))
    if (
        not _same(raw, stored_raw, absolute=1e-12)
        or not same_result
        or not _same(report.get("checks"), (computed if compare_result is None else result).get("checks"), absolute=1e-12)
        or not computed["passed"]
    ):
        raise CaseError("Solid fields/checks do not reproduce from native output.")
    check()
    return {
        "directory": root,
        "case": case,
        "result": computed,
        "report": report,
        "raw": raw,
    }


def copy_solid_run(directory, output):
    loaded = read_solid_run(directory)
    src = loaded["directory"].resolve()
    parent = Path(output).resolve()
    if parent == src or src in parent.parents:
        raise CaseError("Copy destination must be outside the original archive.")
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".solid-stage-" + uuid4().hex)
    stage.mkdir()
    try:
        for name in ["run.json", *loaded["report"]["files"]]:
            p = stage / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_bytes(src / name))
        read_solid_run(stage)
        dest = parent / ("solid-copy-" + uuid4().hex[:12])
        stage.rename(dest)
        return dest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def read_for_export(directory):
    root = Path(directory)
    if not root.is_symlink() and _json(_bytes(root / "run.json", 128*1024), "run.json").get("kind") == "printed_static_run":
        from .print_strength import reopen
        return reopen(directory)
    return read_solid_run(directory)


def export_solid_csv(directory, output):
    import csv

    loaded = read_for_export(directory)
    parent = Path(output).resolve()
    src = loaded["directory"].resolve()
    if parent == src or src in parent.parents:
        raise CaseError("Export outside the immutable run directory.")
    parent.mkdir(parents=True, exist_ok=True)
    folder = parent / ("solid-csv-" + uuid4().hex[:12])
    folder.mkdir()
    c, r = loaded["case"], loaded["result"]
    with (folder / "nodes.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "node_id_zero_based",
                "x_m",
                "y_m",
                "z_m",
                "ux_m",
                "uy_m",
                "uz_m",
                "rx_n",
                "ry_n",
                "rz_n",
                "sxx_pa",
                "syy_pa",
                "szz_pa",
                "sxy_pa",
                "syz_pa",
                "szx_pa",
                "von_mises_pa",
                "principal_max_pa",
                "principal_mid_pa",
                "principal_min_pa",
            ]
        )
        for i, x in enumerate(c.mesh.nodes):
            w.writerow(
                [
                    i,
                    *x,
                    *r["displacement_m"][i],
                    *r["reaction_n"][i],
                    *r["nodal_stress_pa"][i],
                    r["nodal_von_mises_pa"][i],
                    *r["nodal_principal_pa"][i],
                ]
            )
    with (folder / "integration-points.csv").open(
        "w", encoding="utf-8", newline=""
    ) as f:
        w = csv.writer(f)
        w.writerow(
            [
                "element_id_zero_based",
                "integration_point_one_based",
                "sxx_pa",
                "syy_pa",
                "szz_pa",
                "sxy_pa",
                "syz_pa",
                "szx_pa",
                "von_mises_pa",
                "principal_max_pa",
                "principal_mid_pa",
                "principal_min_pa",
            ]
        )
        for e, row in enumerate(r["ip_stress_pa"]):
            for q, s in enumerate(row):
                w.writerow(
                    [
                        e,
                        q + 1,
                        *s,
                        r["ip_von_mises_pa"][e][q],
                        *r["ip_principal_pa"][e][q],
                    ]
                )
    if "print_strength" in r:
        peaks = r["print_strength"]["element_peaks"]
        with (folder / "printed-limits.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["element_id_zero_based", "print_utilization", "interlayer_utilization"])
            for i, pair in enumerate(zip(peaks["print_utilization"], peaks["interlayer_utilization"])):
                writer.writerow([i, *pair])
    (folder / "README.txt").write_text(
        "SI units. nodes.csv stress is native extrapolated/averaged nodal stress. integration-points.csv contains unaveraged native C3D10 Gauss-point stress. IDs refer to request.json.\n",
        encoding="utf-8",
    )
    return folder
