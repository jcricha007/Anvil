"""Portable harmonic recipes bound to an embedded, replay-checked eigenbasis.

No harmonic native solve or stress reconstruction is claimed. Fields are always
recomputed rather than trusted from a cached response file.
"""
import csv
import hashlib
import json
import shutil
from pathlib import Path
from uuid import uuid4

from .beam_archives import _bytes, _json
from .eigen_archives import copy_eigen_run, _outside
from .harmonic import HarmonicRequest, reconstruct_harmonic, component_fields
from .io import case_digest
from .models import CaseError

FIELDS = ("displacement_m", "velocity_m_s", "acceleration_m_s2")


def _identity(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _report(request, root, response):
    return dict(schema_version="1.0", kind="harmonic_reconstruction_archive",
                status="reconstruction_replayed", native_harmonic_executed=False,
                provenance=response["provenance"], request_sha256=case_digest(request),
                eigen_request_sha256=response["eigen_request_sha256"],
                executable_sha256=response["executable_sha256"],
                eigen_manifest_sha256=hashlib.sha256(_bytes(root / "eigen/run.json")).hexdigest(),
                frequencies_hz=request.frequencies_hz, nodes=len(request.case.mesh.nodes),
                phasor_convention="peak; real(F exp(+i omega t)); SI")


def read_harmonic_run(directory, *, expected_report=None):
    """Replay embedded source and reconstruct every field; never launch a solver."""
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise CaseError("Choose a regular harmonic reconstruction archive.")
    request = HarmonicRequest.model_validate(_json(_bytes(root / "request.json"), "request.json"))
    saved = _json(_bytes(root / "run.json", 128 * 1024), "run.json")
    response = reconstruct_harmonic(request, root / "eigen")
    report = _report(request, root, response)
    if _identity(saved) != _identity(report):
        raise CaseError("Harmonic archive identity does not match replayed evidence.")
    if expected_report is not None and _identity(expected_report) != _identity(report):
        raise CaseError("Harmonic review snapshot is stale.")
    return dict(directory=root, request=request, report=report, result=response)


def create_harmonic_run(request, eigen_directory, output):
    """Create a portable directory outside the source; publish its report last."""
    request = HarmonicRequest.model_validate(request.model_dump() if isinstance(request, HarmonicRequest) else request)
    target = _outside(eigen_directory, output)
    if target.exists():
        raise CaseError("Choose a new harmonic archive directory.")
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.parent / (".harmonic-stage-" + uuid4().hex)
    stage.mkdir()
    try:
        source = copy_eigen_run(eigen_directory, stage)
        source.rename(stage / "eigen")
        response = reconstruct_harmonic(request, stage / "eigen")
        (stage / "request.json").write_text(request.model_dump_json(indent=2), encoding="utf-8")
        (stage / "run.json").write_text(json.dumps(_report(request, stage, response), indent=2, allow_nan=False), encoding="utf-8")
        read_harmonic_run(stage)
        # Reserve the destination exclusively on every platform. A directory
        # rename would replace a concurrently created empty directory on POSIX.
        target.mkdir()
        for name in ("eigen", "request.json", "run.json"):
            (stage / name).rename(target / name)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def export_harmonic_csv(directory, output, *, expected_report=None):
    """Replayed nodal component phasors, peak amplitudes and radians (zero: blank)."""
    loaded = read_harmonic_run(directory, expected_report=expected_report)
    target = _outside(directory, output)
    if target.suffix.lower() != ".csv" or target.exists():
        raise CaseError("Choose a new CSV file outside the harmonic archive.")
    # Exclusive creation also protects concurrent output files.
    with target.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["frequency_hz", "node_zero_based", "axis", "quantity_SI", "real", "imaginary", "peak_amplitude", "phase_rad"])
        for key in FIELDS:
            values = loaded["result"][key]
            components = component_fields(values)
            for i, frequency in enumerate(loaded["request"].frequencies_hz):
                for node in range(values.shape[1]):
                    for axis in range(3):
                        writer.writerow([frequency, node, "xyz"[axis], key,
                            *[components[field][i][node][axis] for field in ("real", "imaginary", "amplitude", "phase_rad")]])
    return target
