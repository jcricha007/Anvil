"""Read portable solved runs without importing or executing a solver backend."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field

from .io import case_digest
from .models import AnalysisCase, AnalysisResult, CaseError, Record
from .regions import MeshProject, build_region_case
from .reporting import ResultSummary, summarize_result

MAX_PAYLOAD_BYTES = 64*1024*1024
REQUIRED_FILES = {"case.json", "result.json", "summary.json", "nodes.csv", "elements.csv"}
ALLOWED_FILES = REQUIRED_FILES | {"mesh-project.json"}


class RunManifest(Record):
    schema_version: Literal["1.0"]
    created_utc: str
    case_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    application_version: str
    backend: str
    backend_version: str
    files: dict[str, str]


@dataclass
class LoadedRun:
    directory: Path
    manifest: RunManifest
    case: AnalysisCase
    result: AnalysisResult
    summary: ResultSummary
    mesh_project: MeshProject | None = None


def _json_bytes(raw: bytes, label: str):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CaseError(f"{label}: expected valid UTF-8 JSON.") from exc


def _bounded_bytes(path, limit, label):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise CaseError(f"{label}: file exceeds the archive read limit.")
    return raw


def _equivalent(left, right):
    # Recomputing centroids/norms can differ by a few ulps across platforms.
    if isinstance(left, float):
        return bool(np.isclose(left, right, rtol=1e-10, atol=1e-14))
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(_equivalent(a, b) for a, b in zip(left, right))
    return left == right


def read_run(path: str | Path) -> LoadedRun:
    """Verify the complete single-run manifest, then restore its typed records.

    Accept a run folder or its manifest.json. Study roots contain separate
    per-level runs; they are not silently interpreted as a single solution.
    """
    path = Path(path)
    if path.is_file():
        if path.name != "manifest.json":
            raise CaseError("Choose an exported run folder or its manifest.json.")
        path = path.parent
    root = path.resolve(strict=True)
    manifest_path = root/"manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise CaseError("Run folder must contain a regular manifest.json file.")
    if manifest_path.stat().st_size > 65536:
        raise CaseError("Run manifest must be a regular file no larger than 64 KiB.")
    data = _json_bytes(_bounded_bytes(manifest_path, 65536, "manifest.json"), "manifest.json")
    if not isinstance(data, dict):
        raise CaseError("Run manifest must be a JSON object.")
    if "stop_reason" in data and "case_sha256" not in data:
        raise CaseError("This is a full-study archive. Open an individual run folder inside its levels directory.")
    manifest = RunManifest.model_validate(data)
    if not REQUIRED_FILES <= manifest.files.keys() or not manifest.files.keys() <= ALLOWED_FILES:
        raise CaseError("Single-run manifest must list case/result/summary JSON and node/element CSV, with only an optional mesh-project.json.")
    payloads = {}
    for name, expected in manifest.files.items():
        # Only the exact supported filenames above are opened; no paths or URLs.
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            raise CaseError(f"Invalid SHA-256 for {name}.")
        payload = root/name
        if payload.is_symlink() or not payload.is_file():
            raise CaseError(f"Missing or linked run payload: {name}.")
        if payload.stat().st_size > MAX_PAYLOAD_BYTES:
            raise CaseError(f"Run payload {name} exceeds the 64 MiB read limit.")
        raw = _bounded_bytes(payload, MAX_PAYLOAD_BYTES, name)
        if hashlib.sha256(raw).hexdigest() != expected:
            raise CaseError(f"Checksum mismatch for {name}; the run is incomplete or has changed.")
        if name.endswith(".json"):
            payloads[name] = _json_bytes(raw, name)
    case = AnalysisCase.model_validate(payloads["case.json"])
    result = AnalysisResult.model_validate(payloads["result.json"])
    summary = ResultSummary.model_validate(payloads["summary.json"])
    if manifest.case_sha256 != case_digest(case) or result.case_name != case.name:
        raise CaseError("Run manifest/result does not identify the archived case.")
    for key in ("application_version", "backend", "backend_version"):
        if getattr(manifest, key) != getattr(result, key):
            raise CaseError(f"Manifest {key} does not match the archived result.")
    computed = summarize_result(case, result, support_exclusion_distance_m=summary.support_exclusion_distance_m)
    for key, value in computed.model_dump().items():
        # Preserve historical wording, while checking all numerical/location data.
        if key != "warnings" and not _equivalent(value, getattr(summary, key)):
            raise CaseError(f"Archived summary field {key} does not match the case/result.")
    if not _equivalent(computed.max_displacement_m, result.max_displacement_m) or not _equivalent(computed.global_max_von_mises_pa, result.max_von_mises_pa):
        raise CaseError("Archived result maxima do not match its fields.")
    project = None
    if "mesh-project.json" in payloads:
        project = MeshProject.model_validate(payloads["mesh-project.json"])
        if case_digest(build_region_case(project)) != manifest.case_sha256:
            raise CaseError("Archived mesh project does not compile to the solved case.")
    return LoadedRun(root, manifest, case, result, summary, project)
