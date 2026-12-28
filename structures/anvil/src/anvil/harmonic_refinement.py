"""Explicit, bounded resonance-window sampling of checked harmonic evidence."""
import argparse
import json
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .beam_archives import _bytes, _json
from .harmonic_studies import HarmonicSensitivityRequest, LIMITS, study_harmonic_sensitivity
from .io import case_digest
from .models import Record


class ResonanceWindow(Record):
    lower_hz: FiniteFloat = Field(ge=0)
    upper_hz: FiniteFloat = Field(gt=0)
    intervals: StrictInt = Field(default=8, ge=2, le=64)

    @model_validator(mode="after")
    def supported(self):
        if self.lower_hz >= self.upper_hz:
            raise ValueError("Resonance window endpoints must be increasing.")
        if np.any(np.diff(np.linspace(self.lower_hz, self.upper_hz, self.intervals + 1)) <= 0):
            raise ValueError("Window frequencies cannot be represented distinctly.")
        return self


class HarmonicRefinementRequest(Record):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["harmonic_frequency_refinement"] = "harmonic_frequency_refinement"
    study: HarmonicSensitivityRequest
    windows: list[ResonanceWindow] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def supported(self):
        self.refined_study()
        return self

    def refined_study(self):
        """Union explicit window samples with the original grid; never drop samples.

        The usual 76 coarse / 301 fine and component-sample limits still apply.
        Overlapping windows and exact duplicate samples are harmless. Nearly
        coincident samples that cannot support four distinct subintervals fail.
        """
        original = self.study.harmonic.frequencies_hz
        values = set(original)
        for window in self.windows:
            if window.lower_hz < original[0] or window.upper_hz > original[-1]:
                raise ValueError("Each resonance window must lie inside the original frequency band.")
            values.update(np.linspace(window.lower_hz, window.upper_hz, window.intervals + 1).tolist())
        if values == set(original):
            raise ValueError("Windows must add at least one new coarse frequency.")
        data = self.study.model_dump()
        data["harmonic"]["frequencies_hz"] = sorted(values)
        return HarmonicSensitivityRequest.model_validate(data)


def study_harmonic_refinement(request, eigen_directory):
    """Recompute baseline and refined evidence without changing acceptance gates."""
    plan = HarmonicRefinementRequest.model_validate(
        request.model_dump() if isinstance(request, HarmonicRefinementRequest) else request)
    refined_plan = plan.refined_study()
    baseline = study_harmonic_sensitivity(plan.study, eigen_directory)
    refined = study_harmonic_sensitivity(refined_plan, eigen_directory)
    for key in ("eigen_manifest_sha256", "eigen_request_sha256", "executable_sha256"):
        if baseline[key] != refined[key]:
            raise ValueError("Source identity changed between baseline and refined evaluations.")
    return dict(
        schema_version="1.0", kind="harmonic_frequency_refinement_evidence",
        request=plan.model_dump(mode="json"), request_sha256=case_digest(plan),
        baseline=baseline, refined=refined,
        criteria_met=refined["criteria_met"], status=refined["status"],
        native_harmonic_executed=False,
        limitations=LIMITS + " Explicit windows do not discover all resonances. "
        "No interpolation, automatic convergence or peak guarantee is implied. "
        "Baseline evidence is retained even when its criteria fail.")


def export_harmonic_refinement(request, eigen_directory, output):
    from .nonlinear_archives import _outside
    path = _outside(eigen_directory, output)
    if path.exists() or path.suffix.lower() != ".json":
        raise ValueError("Choose a new JSON evidence file outside the source archive.")
    result = study_harmonic_refinement(request, eigen_directory)
    encoded = json.dumps(result, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(encoded)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Explicit resonance sampling; not continuous-frequency convergence.")
    parser.add_argument("request", type=Path)
    parser.add_argument("eigen_directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        request = HarmonicRefinementRequest.model_validate(_json(_bytes(args.request), "refinement request"))
        result = export_harmonic_refinement(request, args.eigen_directory, args.output)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(result["status"])
    print(result["limitations"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
