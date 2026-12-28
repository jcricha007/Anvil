"""Local modal/frequency sensitivity of checked harmonic reconstructions.

No native harmonic solve, stress recovery, or continuous-frequency peak bound.
"""
import argparse
import hashlib
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .harmonic import HarmonicRequest, MAX_COMPONENT_SAMPLES, modal_harmonic_response
from .models import Record
from .beam_archives import _bytes, _json

FIELDS = {"displacement_m": "m", "velocity_m_s": "m/s", "acceleration_m_s2": "m/s^2"}
LIMITS = ("Local modal/frequency sensitivity only; not mesh convergence, global modal "
          "convergence, native harmonic validation, stress qualification or a "
          "continuous-frequency peak bound. Peaks are exact over forcing phase "
          "at each sampled frequency, not between sampled frequencies.")


def vector_cycle_peak(phasor):
    """Exact Euclidean vector peak over a common forcing phase, last axis = xyz.

    Re(z exp(i theta)) = real(z) cos(theta) - imag(z) sin(theta).
    The largest singular value of [real(z), -imag(z)] is its cycle peak.
    Scaling before the 2x2 Gram eigensolve avoids overflow/underflow.
    Returned maximizing phases are modulo pi (the opposite sign is also a peak).
    """
    z = np.asarray(phasor, dtype=complex)
    if z.ndim < 1 or z.shape[-1] != 3 or not np.isfinite(z).all():
        raise ValueError("Supply finite xyz phasors.")
    scale = np.maximum(np.max(abs(z.real), axis=-1), np.max(abs(z.imag), axis=-1))
    safe = np.where(scale == 0, 1., scale)
    a, b = z.real / safe[..., None], -z.imag / safe[..., None]
    aa, bb, ab = np.sum(a*a, axis=-1), np.sum(b*b, axis=-1), np.sum(a*b, axis=-1)
    value = (aa + bb + np.hypot(aa-bb, 2*ab)) / 2
    with np.errstate(over="ignore", invalid="ignore"):
        peak = np.sqrt(np.maximum(value, 0)) * scale
    if not np.isfinite(peak).all():
        raise ValueError("Vector cycle peaks must be finite.")
    phase = np.mod(.5*np.arctan2(2*ab, aa-bb), np.pi)
    return {"amplitude": peak, "phase_rad": np.where(scale == 0, 0., phase)}


class HarmonicSensitivityRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["harmonic_sensitivity"] = "harmonic_sensitivity"
    harmonic: HarmonicRequest
    mode_counts: list[StrictInt] = Field(min_length=3, max_length=3)
    relative_tolerance: FiniteFloat = Field(default=.02, gt=0, le=1)
    displacement_absolute_m: FiniteFloat = Field(default=1e-12, ge=0)
    velocity_absolute_m_s: FiniteFloat = Field(default=1e-12, ge=0)
    acceleration_absolute_m_s2: FiniteFloat = Field(default=1e-12, ge=0)

    @model_validator(mode="after")
    def supported(self):
        counts = self.mode_counts
        if not 1 <= counts[0] < counts[1] < counts[2] == self.harmonic.modes:
            raise ValueError("Supply three increasing mode counts ending at the source mode count.")
        frequencies = self.harmonic.frequencies_hz
        fine_count = 4*(len(frequencies)-1)+1
        if len(frequencies) < 2 or fine_count > 301:
            raise ValueError("Supply 2-76 coarse frequencies for nested 1x/2x/4x grids.")
        if fine_count * len(self.harmonic.case.mesh.nodes) * 3 > MAX_COMPONENT_SAMPLES:
            raise ValueError("Finest frequency grid exceeds the component-frequency budget.")
        frequency_grid(frequencies, 4)
        return self


def frequency_grid(frequencies, refinement):
    """Subdivide every coarse interval while retaining its exact endpoints."""
    if refinement not in (1, 2, 4):
        raise ValueError("Refinement must be 1, 2 or 4.")
    values = np.asarray(frequencies, dtype=float)
    if values.ndim != 1 or len(values) < 2 or not np.isfinite(values).all() or np.any(np.diff(values) <= 0):
        raise ValueError("Supply increasing finite coarse frequencies.")
    out = np.concatenate([np.linspace(a, b, refinement+1)[:-1] for a, b in zip(values[:-1], values[1:])] + [values[-1:]])
    if np.any(np.diff(out) <= 0):
        raise ValueError("Refined frequencies cannot be represented distinctly.")
    return out


def _peak(field, frequencies):
    peak = vector_cycle_peak(field)
    fi, node = np.unravel_index(np.argmax(peak["amplitude"]), peak["amplitude"].shape)
    return dict(amplitude=float(peak["amplitude"][fi, node]),
                frequency_hz=float(frequencies[fi]), node=int(node),
                phase_rad=float(peak["phase_rad"][fi, node]))


def _check(error, scale, absolute, relative):
    allowed = absolute + relative*scale
    if not np.isfinite([error, scale, allowed]).all():
        raise ValueError("Sensitivity comparison overflowed.")
    return dict(error=float(error), scale=float(scale), allowed=float(allowed), passed=bool(error <= allowed))


def _compare(left, right, absolute, relative, components):
    checks = {}
    for key in FIELDS:
        a, b = left[key], right[key]
        pa, pb = vector_cycle_peak(a)["amplitude"], vector_cycle_peak(b)["amplitude"]
        peak_scale = float(max(np.max(pa), np.max(pb)))
        node_errors = abs(np.max(pa, axis=0) - np.max(pb, axis=0))
        entry = {"sampled_node_cycle_peaks": _check(float(np.max(node_errors)), peak_scale, absolute[key], relative)}
        entry["sampled_node_cycle_peaks"]["worst_node"] = int(np.argmax(node_errors))
        if components:
            with np.errstate(over="ignore", invalid="ignore"):
                error = float(np.max(abs(b-a)))
                scale = float(max(np.max(abs(a)), np.max(abs(b))))
            entry["complex_components"] = _check(error, scale, absolute[key], relative)
        entry["unit"] = FIELDS[key]
        entry["passed"] = all(v["passed"] for v in entry.values() if isinstance(v, dict))
        checks[key] = entry
    return dict(checks=checks, passed=all(v["passed"] for v in checks.values()))


def study_harmonic_sensitivity(request, eigen_directory):
    """Replay one full native eigenarchive, then compare prefix bases and grids.

    Three mode counts are evaluated at the finest grid. The full basis is also
    evaluated at the two coarser grids. Both final neighboring edges must pass.
    Prefixes that split near-repeated modes (relative frequency gap <= 0.1%)
    are refused because arbitrary eigenvectors within a cluster are not stable.
    """
    from .eigen_archives import read_eigen_run
    from .eigen_results import UpperMatrix
    from .modal_participation import modal_matrix
    from .io import case_digest
    from .solids import applied_forces

    plan = HarmonicSensitivityRequest.model_validate(request.model_dump() if isinstance(request, HarmonicSensitivityRequest) else request)
    r = plan.harmonic
    manifest = _bytes(Path(eigen_directory) / "run.json", 128 * 1024)
    loaded = read_eigen_run(eigen_directory)
    if _json(manifest, "run.json") != loaded["report"]:
        raise ValueError("Source manifest changed during replay.")
    er = r.eigen_request()
    if case_digest(er) != case_digest(loaded["request"]):
        raise ValueError("Sensitivity request does not match the checked native eigenarchive.")
    mass, indices = modal_matrix(er, eigen_directory)
    stiffness = UpperMatrix(Path(eigen_directory) / "matrices/model.sti", len(indices))
    modes = loaded["result"]["modes"]
    omega = np.sqrt([m["eigenvalue"] for m in modes])
    for count in plan.mode_counts[:-1]:
        if (omega[count]-omega[count-1])/max(omega[count], omega[count-1]) <= .001:
            raise ValueError("A requested modal prefix splits a near-repeated mode cluster.")
    shapes = np.array([m["shape_unit_peak"] for m in modes]).reshape(r.modes, -1).T
    force = applied_forces(r.case).ravel()[indices] * r.load_factor
    full_size = shapes.shape[0]
    grids = {n: frequency_grid(r.frequencies_hz, n) for n in (1, 2, 4)}
    absolute = dict(zip(FIELDS, [plan.displacement_absolute_m, plan.velocity_absolute_m_s, plan.acceleration_absolute_m_s2]))

    def evaluate(count, refinement):
        hz = grids[refinement]
        response = modal_harmonic_response(omega[:count], shapes[indices, :count], mass, stiffness, force, hz, r.damping_ratio)
        for key in FIELDS:
            full = np.zeros((len(hz), full_size), dtype=complex)
            full[:, indices] = response[key]
            response[key] = full.reshape(len(hz), -1, 3)
        row = dict(mode_count=count, refinement=refinement, frequencies_hz=hz.tolist(),
                   peaks={key: _peak(response[key], hz) for key in FIELDS})
        return response, row

    rows, edges = [], []
    previous = None
    for count in plan.mode_counts:
        current, row = evaluate(count, 4)
        rows.append(row)
        if previous is not None:
            edge = _compare(previous, current, absolute, plan.relative_tolerance, True)
            edge.update(kind="modal", from_modes=previous_count, to_modes=count,
                        acceptance=count == r.modes, refinement=4)
            edges.append(edge)
        previous, previous_count = current, count
    # Coarse responses are exact subsets of the same fully checked finest-grid
    # reconstruction; no additional native solve or lower-quality interpolation.
    finest = previous
    previous = None
    for refinement in (1, 2, 4):
        current = {key: finest[key][::4//refinement] for key in FIELDS}
        if refinement != 4:
            rows.append(dict(mode_count=r.modes, refinement=refinement,
                             frequencies_hz=grids[refinement].tolist(),
                             peaks={key: _peak(current[key], grids[refinement]) for key in FIELDS}))
        if previous is not None:
            edge = _compare(previous, current, absolute, plan.relative_tolerance, False)
            edge.update(kind="frequency", from_refinement=refinement//2,
                        to_refinement=refinement, mode_count=r.modes, acceptance=refinement == 4)
            edges.append(edge)
        previous = current
    if _bytes(Path(eigen_directory) / "run.json", 128 * 1024) != manifest:
        raise ValueError("Source manifest changed during sensitivity evaluation.")
    passed = all(e["passed"] for e in edges if e["acceptance"])
    return dict(schema_version="1.0", kind="harmonic_sensitivity_evidence",
                request=plan.model_dump(mode="json"), request_sha256=case_digest(plan),
                eigen_request_sha256=loaded["report"]["request_sha256"],
                eigen_manifest_sha256=hashlib.sha256(manifest).hexdigest(),
                executable_sha256=loaded["report"]["executable_sha256"],
                provenance="replay_checked_native_eigenbasis_modal_reconstruction",
                native_harmonic_executed=False, criteria_met=passed,
                status="local_sensitivity_criteria_met" if passed else "local_sensitivity_criteria_not_met",
                source_mode_count=r.modes, rows=rows, edges=edges, limitations=LIMITS)


def export_harmonic_sensitivity(request, eigen_directory, output):
    """Replay evidence and exclusively create a new JSON outside the source."""
    from .nonlinear_archives import _outside
    path = _outside(eigen_directory, output)
    if path.exists() or path.suffix.lower() != ".json":
        raise ValueError("Choose a new JSON evidence file outside the source archive.")
    result = study_harmonic_sensitivity(request, eigen_directory)
    encoded = json.dumps(result, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(encoded)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Checked harmonic modal/frequency sensitivity; not native harmonic FEA.")
    parser.add_argument("request", type=Path, help="HarmonicSensitivityRequest JSON")
    parser.add_argument("eigen_directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        request = HarmonicSensitivityRequest.model_validate(_json(_bytes(args.request), "study request"))
        result = export_harmonic_sensitivity(request, args.eigen_directory, args.output)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(result["status"])
    print(LIMITS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
