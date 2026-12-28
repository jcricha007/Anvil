"""Complete native evidence replay and snapshot-bound forced-response exports."""

import csv
import hashlib
import re
from pathlib import Path, PurePosixPath
from uuid import uuid4
import numpy as np
from .models import CaseError
from .beam_archives import _bytes, _json, _same
from .mystran_native import MAX_WORK_BYTES
from .io import case_digest
from .nonlinear_archives import _outside
from .forced_dynamics import ForcedDynamicsRequest
from .forced_dynamics_native import forced_decks, check_stage
from .forced_dynamics_results import forced_result


def same_forced_deck(stored, expected, stage):
    """Bind every keyword/mesh/history byte; allow only CLOAD quadrature roundoff.

    Quadratic face integration has cancelling corner loads near zero. Their
    last bits depend on the BLAS kernel. Compare dense force vectors at 1e-12
    of the largest requested nodal force, including the deck's 13-digit print
    precision. This is distinct from any response acceptance tolerance.
    """
    if stored == expected:
        return True
    if stage != "dynamic":
        return False
    marker = b"*CLOAD, AMPLITUDE=HISTORY\n"
    vectors, boundaries = [], []
    for text in (stored, expected):
        if text.count(marker) != 1:
            return False
        head, _, tail = text.partition(marker)
        loads, separator, suffix = tail.partition(b"*NODE FILE")
        if not separator:
            return False
        values, previous = {}, (0, 0)
        for line in loads.splitlines():
            parts = line.split(b",")
            if len(parts) != 3 or not all(
                re.fullmatch(rb"[1-9][0-9]*", p) for p in parts[:2]
            ):
                return False
            key = (int(parts[0]), int(parts[1]))
            try:
                value = float(parts[2])
            except ValueError:
                return False
            if key <= previous or key[1] not in (1, 2, 3) or not np.isfinite(value):
                return False
            values[key] = value
            previous = key
        vectors.append(values)
        boundaries.append((head, suffix))
    if boundaries[0] != boundaries[1]:
        return False
    a, b = vectors
    # The exact mesh header bounds permissible node IDs even for zero entries.
    node_count = (
        expected.partition(b"*NODE\n")[2].partition(b"*ELEMENT")[0].count(b"\n")
    )
    if any(node > node_count for node, _ in a):
        return False
    scale = max((abs(v) for v in b.values()), default=0)
    return all(
        abs(a.get(k, 0) - b.get(k, 0)) <= 1e-12 * (scale + abs(b.get(k, 0)))
        for k in a.keys() | b.keys()
    )


def same_forced_result(stored, result, case):
    """Replay stress-subtraction diagnostics at their Float64 operand scale."""
    from .solids import GAUSS, gradients, elasticity, strain_vector

    if not isinstance(stored, dict) or stored.keys() != result.keys():
        return False
    if not all(
        _same(stored[k], v, absolute=1e-12) for k, v in result.items() if k != "frames"
    ):
        return False
    saved = stored["frames"]
    if not isinstance(saved, list) or len(saved) != len(result["frames"]):
        return False
    x, t = np.asarray(case.mesh.nodes), np.asarray(case.mesh.tetrahedra)
    c = abs(elasticity(case.material))
    g = [[abs(gradients(x[row], point)[1]) for point in GAUSS] for row in t]
    diagnostic = "maximum_stress_difference_pa"
    for a, b in zip(saved, result["frames"]):
        if not isinstance(a, dict) or a.keys() != b.keys():
            return False
        if not all(
            _same(a[k], v, absolute=1e-12) for k, v in b.items() if k != diagnostic
        ):
            return False
        u = abs(np.asarray(b["displacement_m"]))
        operand_scale = max(
            float(np.max(c @ strain_vector(u[row], point)))
            for row, points in zip(t, g)
            for point in points
        )
        bound = max(1e-12, 128 * np.finfo(float).eps * operand_scale)
        if not _same(a[diagnostic], b[diagnostic], absolute=bound):
            return False
    return True


def dynamics_inventory(directory, maximum=256):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Select a regular forced-response archive directory.")
    root = root.resolve()
    report = _json(_bytes(root / "run.json", 1024 * 1024), "run.json")
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or not 1 <= len(files) <= maximum
        or report.get("oversize_artifacts") != []
    ):
        raise CaseError("Incomplete forced-response inventory.")
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked forced-response artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != files.keys():
        raise CaseError("Forced-response inventory must cover every artifact.")
    total = 0
    for name, digest in files.items():
        parts = PurePosixPath(name).parts
        if (
            not 1 <= len(parts) <= 8
            or name != "/".join(parts)
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
        ):
            raise CaseError("Unsafe forced-response archive path.")
        data = _bytes(root / name)
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Forced-response checksum/size mismatch.")
    return root, report


def read_forced_run(directory, *, expected_report=None):
    root, report = dynamics_inventory(directory)
    expected = dict(
        schema_version="1.0",
        kind="forced_dynamics_run",
        backend="calculix",
        backend_version="2.23",
        native_solver_executed=True,
        native_solver_completed=True,
        passed=True,
        status="response_checks_passed",
    )
    if (
        any(report.get(k) != v for k, v in expected.items())
        or "error" in report
        or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only complete checked native forced responses can be reopened."
        )
    if expected_report is not None and expected_report != report:
        raise CaseError("Forced-response archive changed since review; reopen it.")
    request = ForcedDynamicsRequest.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(request):
        raise CaseError("Forced-response request digest mismatch.")
    for stage, deck in forced_decks(request).items():
        if not same_forced_deck(
            _bytes(root / stage / "model.inp"), deck.encode("ascii"), stage
        ):
            raise CaseError("Forced-response native input differs from request.")
        check_stage(root / stage)
        state = report.get(stage + "_execution", {})
        if any(
            state.get(k, [])
            for k in ["native_work_skipped_artifacts", "oversize_artifacts"]
        ):
            raise CaseError("Incomplete native forced-response staging.")
    if _bytes(root / "native/model.eig") != _bytes(root / "dynamic/model.eig"):
        raise CaseError(
            "Dynamic native mode basis differs from the checked frequency stage."
        )
    result = forced_result(request, root)
    if (
        not result["passed"]
        or not same_forced_result(
            _json(_bytes(root / "result.json"), "result.json"), result, request.case
        )
        or not _same(
            report.get("frame_checks"),
            [f["checks"] for f in result["frames"]],
            absolute=1e-12,
        )
    ):
        raise CaseError(
            "Forced-response fields/checks do not reproduce from native output."
        )
    return dict(
        directory=root, request=request, case=request.case, result=result, report=report
    )


def export_forced_csv(directory, output, *, expected_report=None):
    loaded = read_forced_run(directory, expected_report=expected_report)
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".csv":
        raise CaseError("Choose a new CSV outside the source archive.")
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".forced-" + uuid4().hex + ".csv")
    try:
        with stage.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            keys = [
                "step",
                "time_s",
                "load_factor",
                "kinetic_energy_j",
                "strain_energy_j",
                "reference_external_work_j",
                "reference_damping_loss_j",
            ]
            w.writerow(
                keys
                + [
                    "peak_sample_displacement_m",
                    "peak_sample_speed_m_s",
                    "peak_sample_ip_von_mises_pa",
                ]
            )
            for row in loaded["result"]["frames"]:
                w.writerow(
                    [row[k] for k in keys]
                    + [
                        np.linalg.norm(row["displacement_m"], axis=1).max(),
                        np.linalg.norm(row["velocity_m_s"], axis=1).max(),
                        np.max(row["ip_von_mises_pa"]),
                    ]
                )
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path


def export_forced_vtu(directory, output, step, *, expected_report=None):
    from .solid_viewer import solid_grid

    loaded = read_forced_run(directory, expected_report=expected_report)
    if (
        isinstance(step, bool)
        or not isinstance(step, int)
        or not 1 <= step <= len(loaded["result"]["frames"])
    ):
        raise CaseError("Choose a completed physical-time step (one-based).")
    path = _outside(directory, output)
    if path.exists() or path.suffix.lower() != ".vtu":
        raise CaseError("Choose a new VTU outside the source archive.")
    frame = loaded["result"]["frames"][step - 1]
    grid = solid_grid(loaded["case"])
    grid.point_data["displacement_m"] = frame["displacement_m"]
    grid.point_data["velocity_m_s"] = frame["velocity_m_s"]
    grid.cell_data["native_ip_stress_pa_xx_yy_zz_xy_yz_zx"] = np.asarray(
        frame["ip_stress_pa"]
    ).reshape(-1, 24)
    grid.cell_data["native_ip_von_mises_pa"] = frame["ip_von_mises_pa"]
    grid.field_data["physical_time_s"] = [frame["time_s"]]
    grid.field_data["request_sha256"] = [loaded["report"]["request_sha256"]]
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".forced-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
