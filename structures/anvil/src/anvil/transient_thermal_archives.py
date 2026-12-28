"""Recompute every timestep from immutable native fields before review/export."""

import csv
import hashlib
import re
from pathlib import Path, PurePosixPath
from uuid import uuid4
import numpy as np
from .models import CaseError
from .beam_archives import _bytes, _json, _same
from .thermal import ELMER_VERSION, ELMER_SOURCE_COMMIT
from .thermal_solid_native import check_thermal_log
from .thermal_solid_archives import _same_recovered_flux
from .transient_thermal import TransientThermalCase, transient_result
from .transient_thermal_native import transient_input_files, read_transient_outputs
from .nonlinear_archives import _outside
from .io import case_digest
from .mystran_native import MAX_WORK_BYTES


def verified_inventory(directory, *, maximum=256):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Select a regular transient thermal archive directory.")
    root = root.resolve()
    report = _json(_bytes(root / "run.json", 1024 * 1024), "run.json")
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or not 1 <= len(files) <= maximum
        or report.get("oversize_artifacts") != []
        or report.get("native_work_skipped_artifacts", []) != []
    ):
        raise CaseError("Incomplete transient archive inventory.")
    actual, size = set(), 0
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked transient archive artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Transient inventory must cover every artifact.")
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            name != "/".join(parts)
            or not 1 <= len(parts) <= 6
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
            or not re.fullmatch(r"[0-9a-f]{64}", str(digest))
        ):
            raise CaseError("Unsafe transient archive path/hash.")
        raw = _bytes(root / name)
        size += len(raw)
        if size > MAX_WORK_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise CaseError("Transient archive checksum/size mismatch.")
    return root, report


def same_transient_result(stored, result, case):
    if not isinstance(stored, dict) or stored.keys() != result.keys():
        return False
    if not all(
        _same(stored[k], result[k], absolute=1e-12) for k in result if k != "steps"
    ):
        return False
    if not isinstance(stored["steps"], list) or len(stored["steps"]) != len(
        result["steps"]
    ):
        return False
    for i, (saved, r) in enumerate(zip(stored["steps"], result["steps"]), 1):
        if not isinstance(saved, dict) or saved.keys() != r.keys():
            return False
        if not all(
            _same(saved[k], r[k], absolute=1e-12) for k in r if k != "ip_heat_flux_w_m2"
        ):
            return False
        if not _same_recovered_flux(saved["ip_heat_flux_w_m2"], r, case.instant(i)):
            return False
    return True


def read_transient_run(directory):
    root, report = verified_inventory(directory)
    required = dict(
        schema_version="1.0",
        kind="transient_thermal_run",
        backend="elmer",
        backend_version=ELMER_VERSION,
        source_commit=ELMER_SOURCE_COMMIT,
        status="heat_checks_passed",
        passed=True,
        native_solver_executed=True,
        native_solver_completed=True,
    )
    if (
        any(report.get(k) != v for k, v in required.items())
        or "error" in report
        or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only complete heat-checked native transient runs can be reopened."
        )
    files = report["files"]
    if (
        not {
            "request.json",
            "result.json",
            "native/version.stdout.log",
            "native/solve.stdout.log",
            "native/solve.stderr.log",
        }
        <= files.keys()
    ):
        raise CaseError("Incomplete native transient evidence.")
    case = TransientThermalCase.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(case):
        raise CaseError("Transient request digest mismatch.")
    for name, content in transient_input_files(case).items():
        key = "native/" + name
        if key not in files or _bytes(root / key) != content.encode("ascii"):
            raise CaseError("Transient native input differs from the case/history.")
    if not re.search(
        r"Version:\s*26\.2(?:\D|$)",
        _bytes(root / "native/version.stdout.log").decode("ascii"),
        re.I,
    ):
        raise CaseError("Transient native version mismatch.")
    check_thermal_log(
        (
            _bytes(root / "native/solve.stdout.log")
            + _bytes(root / "native/solve.stderr.log")
        ).decode("utf-8")
    )
    paths, temperatures = read_transient_outputs(root / "native", case)
    if report.get("temperature_files") != [
        p.relative_to(root).as_posix() for p in paths
    ]:
        raise CaseError("Transient timestep inventory/order mismatch.")
    result = transient_result(case, temperatures)
    stored = _json(_bytes(root / "result.json"), "result.json")
    if not result["passed"]:
        raise CaseError("Recomputed transient physical checks failed.")
    if not same_transient_result(stored, result, case):
        raise CaseError(
            "Transient fields/heat storage do not reproduce from native output."
        )
    checks = [
        dict(
            step=r["step"],
            time_s=r["time_s"],
            checks=r["checks"],
            check_limits=r["check_limits"],
        )
        for r in result["steps"]
    ]
    if not _same(report.get("step_checks"), checks, absolute=1e-12):
        raise CaseError("Transient step check report does not reproduce.")
    return dict(directory=root, case=case, result=result, report=report)


def checked_snapshot(directory, expected_report=None):
    loaded = read_transient_run(directory)
    if expected_report is not None and expected_report != loaded["report"]:
        raise CaseError("Transient archive changed since review; reopen it.")
    return loaded


def export_transient_csv(directory, output, *, expected_report=None):
    loaded = checked_snapshot(directory, expected_report)
    path = _outside(directory, output)
    if path.suffix.lower() != ".csv" or path.exists():
        raise CaseError("Choose a new CSV outside the immutable archive.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".transient-" + uuid4().hex + ".csv")
    try:
        with stage.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "step",
                    "time_s",
                    "dt_s",
                    "body",
                    "minimum_temperature_k",
                    "maximum_temperature_k",
                    "stored_energy_change_j",
                    "integrated_heat_into_body_j",
                    "stored_heat_rate_w",
                    "generated_heat_w",
                    "natural_boundary_heat_into_body_w",
                    "prescribed_temperature_heat_into_body_w",
                    "interface_heat_into_body_w",
                    "heat_balance_error_w",
                ]
            )
            for r in loaded["result"]["steps"]:
                for b in r["bodies"]:
                    w.writerow(
                        [
                            r["step"],
                            r["time_s"],
                            r["dt_s"],
                            b["name"],
                            *[
                                b[k]
                                for k in [
                                    "minimum_temperature_k",
                                    "maximum_temperature_k",
                                    "stored_energy_change_j",
                                    "integrated_heat_into_body_j",
                                    "stored_heat_rate_w",
                                    "generated_heat_w",
                                    "natural_boundary_heat_into_body_w",
                                    "prescribed_temperature_heat_into_body_w",
                                    "interface_heat_into_body_w",
                                    "heat_balance_error_w",
                                ]
                            ],
                        ]
                    )
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path


def export_transient_vtu(directory, output, step, *, expected_report=None):
    from .solid_viewer import solid_grid

    loaded = checked_snapshot(directory, expected_report)
    if (
        isinstance(step, bool)
        or not isinstance(step, int)
        or not 1 <= step <= len(loaded["result"]["steps"])
    ):
        raise CaseError("Select a completed thermal step (one-based).")
    path = _outside(directory, output)
    if path.suffix.lower() != ".vtu" or path.exists():
        raise CaseError("Choose a new VTU outside the immutable archive.")
    c, r = loaded["case"], loaded["result"]["steps"][step - 1]
    grid = solid_grid(c)
    grid.point_data["temperature_k"] = r["temperature_k"]
    grid.point_data["prescribed_temperature_heat_into_solid_w"] = r[
        "prescribed_temperature_heat_into_solid_w"
    ]
    grid.cell_data["body_index_zero_based"] = r["element_body_index"]
    grid.cell_data["recovered_ip_heat_flux_w_m2_xyz"] = np.asarray(
        r["ip_heat_flux_w_m2"]
    ).reshape(-1, 12)
    grid.field_data["time_s"] = [r["time_s"]]
    grid.field_data["step_one_based"] = [step]
    grid.field_data["request_sha256"] = [r["request_sha256"]]
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".transient-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
