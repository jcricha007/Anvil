"""Portable replay of preload, perturbation modes and tangent matrices."""

import hashlib
import re
from pathlib import Path
from .models import CaseError
from .beam_archives import _bytes, _json, _same
from .io import case_digest
from .mystran_native import MAX_WORK_BYTES
from .nonlinear_study_archives import _path
from .nonlinear_archives import read_nonlinear_run
from .solid_nonlinear import matches_dead_force_deck
from .prestressed_modal import PrestressedModalRequest, render_prestressed_deck
from .prestressed_results import prestressed_result
from .modal_participation import modal_participation


def read_prestressed_run(directory, *, expected_report=None):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular prestressed modal archive.")
    report = _json(_bytes(root / "run.json", 256 * 1024), "prestressed run.json")
    required_report = dict(
        schema_version="1.0",
        kind="prestressed_modal_run",
        backend="calculix",
        backend_version="2.23",
        native_solver_executed=True,
        native_solver_completed=True,
        passed=True,
        status="prestressed_checks_passed",
        oversize_artifacts=[],
        linked_artifacts=[],
    )
    if (
        any(report.get(k) != v for k, v in required_report.items())
        or "error" in report
        or not re.fullmatch(r"[0-9a-f]{64}", str(report.get("executable_sha256", "")))
    ):
        raise CaseError(
            "Only completed checked prestressed modal runs can be reviewed."
        )
    if expected_report is not None and report != expected_report:
        raise CaseError(
            "Prestressed archive changed since review; reopen before export or child review."
        )
    pre = report.get("preload_directory")
    if not isinstance(pre, str) or not re.fullmatch(
        r"preload/nonlinear-(?:copy-)?[A-Za-z0-9_.-]+", pre
    ):
        raise CaseError("Invalid prestressed preload path.")
    required = {
        "request.json",
        "result.json",
        pre + "/run.json",
        "native/model.frd",
        "matrices/model.sti",
        "matrices/model.mas",
        "matrices/model.dof",
    }
    for stage in ("native", "matrices"):
        required.update(
            stage + "/" + name
            for name in (
                "model.inp",
                "model.dat",
                "model.sta",
                "model.cvg",
                "solve.stdout.log",
                "version.stdout.log",
            )
        )
    files = report.get("files")
    if (
        not isinstance(files, dict)
        or not required <= files.keys()
        or len(files) > 256
        or "run.json" in files
    ):
        raise CaseError("Incomplete prestressed modal inventory.")
    total = 0
    for name, digest in files.items():
        data = _bytes(_path(root, name))
        total += len(data)
        if total > MAX_WORK_BYTES or hashlib.sha256(data).hexdigest() != digest:
            raise CaseError("Prestressed modal checksum/size mismatch.")
    actual = set()
    for p in root.rglob("*"):
        if p.is_symlink():
            raise CaseError("Linked prestressed artifact.")
        if p.is_file() and p != root / "run.json":
            actual.add(p.relative_to(root).as_posix())
    if actual != set(files):
        raise CaseError("Unlisted or missing prestressed artifact.")
    r = PrestressedModalRequest.model_validate_json(_bytes(root / "request.json"))
    if report.get("request_sha256") != case_digest(r):
        raise CaseError("Prestressed request/report identity mismatch.")
    source = read_nonlinear_run(_path(root, pre))
    digest = hashlib.sha256(_bytes(root / pre / "run.json")).hexdigest()
    if (
        digest != report.get("preload_manifest_sha256")
        or (r.source_manifest_sha256 is not None and digest != r.source_manifest_sha256)
        or case_digest(source["request"]) != case_digest(r.preload)
        or source["report"]["executable_sha256"] != report["executable_sha256"]
    ):
        raise CaseError(
            "Preload identity differs from the modal request or executable."
        )
    for stage in ("native", "matrices"):
        if not matches_dead_force_deck(
            r.case,
            render_prestressed_deck(r, matrices=stage == "matrices").encode("ascii"),
            _bytes(root / stage / "model.inp"),
        ):
            raise CaseError("Prestressed native deck differs from the bound request.")
        log = _bytes(root / stage / "solve.stdout.log").decode("ascii")
        version = _bytes(root / stage / "version.stdout.log").decode("ascii")
        if (
            "Job finished" not in log
            or "*ERROR" in log.upper()
            or "Perturbation parameter is active" not in log
            or not re.search(r"\bVersion\s+2\.23\b", version)
        ):
            raise CaseError("Incomplete native prestressed stage.")
    result = prestressed_result(r, root, source)
    if not _same(
        _json(_bytes(root / "result.json"), "result.json"), result, absolute=1e-10
    ) or not _same(report.get("checks"), result["checks"], absolute=1e-10):
        raise CaseError(
            "Prestressed fields/checks do not reproduce from native output."
        )
    return dict(
        directory=root,
        request=r,
        case=r.case,
        result=result,
        report=report,
        participation=modal_participation(r, result, root),
        preload=source,
    )
