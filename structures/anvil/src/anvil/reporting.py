"""Explicit displacement components and spatially qualified stress reporting."""

import math
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat

from .models import AnalysisCase, AnalysisResult, CaseError, Record


class ResultSummary(Record):
    schema_version: Literal["1.0"] = "1.0"
    case_sha256: str
    min_ux_m: FiniteFloat
    max_ux_m: FiniteFloat
    min_uy_m: FiniteFloat
    max_uy_m: FiniteFloat
    max_abs_ux_m: FiniteFloat
    max_abs_uy_m: FiniteFloat
    max_displacement_m: FiniteFloat
    max_displacement_node: int
    max_displacement_location_m: tuple[FiniteFloat, FiniteFloat]
    displacement_at_max_node_m: tuple[FiniteFloat, FiniteFloat]
    global_max_von_mises_pa: FiniteFloat
    global_peak_element: int
    global_peak_centroid_m: tuple[FiniteFloat, FiniteFloat]
    global_peak_in_support_band: bool
    support_exclusion_distance_m: FiniteFloat
    excluded_elements: int
    included_elements: int
    away_from_supports_max_von_mises_pa: FiniteFloat | None
    away_from_supports_peak_element: int | None
    warnings: list[str] = Field(default_factory=list)


def require_matching_result(case: AnalysisCase, result: AnalysisResult):
    from .io import case_digest
    if result.case_sha256 != case_digest(case):
        raise CaseError("Result belongs to a different case; solve the current case before exporting.")
    n, e = len(case.nodes), len(case.triangles)
    if len(result.displacement_m) != n or len(result.reaction_n) != n or any(
        len(field) != e for field in (result.element_stress_pa, result.element_strain, result.element_von_mises_pa)
    ):
        raise CaseError("Result array lengths do not match the case mesh.")


def support_band_mask(case: AnalysisCase, distance_m: float) -> np.ndarray:
    """Flag centroids within distance of fixed nodes or constrained boundary edges.

    An edge is constrained when it is on the mesh boundary and both endpoints
    share at least one constrained DOF. Interior fixed nodes remain point supports.
    The test uses a physical distance, never a changing number of element rings.
    """
    if not math.isfinite(distance_m) or distance_m < 0:
        raise CaseError("Support exclusion distance must be finite, nonnegative metres.")
    triangles = np.asarray(case.triangles, dtype=int)
    xy = np.asarray(case.nodes)
    centers = xy[triangles].mean(axis=1)
    mask = np.zeros(len(triangles), dtype=bool)
    if distance_m == 0:
        return mask
    if distance_m >= float(np.hypot(*np.ptp(xy, axis=0))):
        return np.ones(len(triangles), dtype=bool)
    fixed = np.zeros((len(xy), 2), dtype=bool)
    for c in case.constraints:
        fixed[c.node] |= (c.ux, c.uy)
    r2 = distance_m**2
    for node in np.flatnonzero(fixed.any(axis=1)):
        delta = centers - xy[node]
        mask |= np.einsum("ij,ij->i", delta, delta) <= r2
        if mask.all():
            return mask
    edges = {}
    for a, b, c in triangles:
        for edge in ((a, b), (b, c), (c, a)):
            key = tuple(sorted(edge))
            edges[key] = edges.get(key, 0) + 1
    for (i, j), count in edges.items():
        if count != 1 or not (fixed[i] & fixed[j]).any():
            continue
        segment = xy[j] - xy[i]
        alpha = np.clip((centers - xy[i]) @ segment / (segment @ segment), 0, 1)
        delta = centers - xy[i] - alpha[:, None]*segment
        mask |= np.einsum("ij,ij->i", delta, delta) <= r2
        if mask.all():
            break
    return mask


def summarize_result(case: AnalysisCase, result: AnalysisResult, *,
                     support_exclusion_distance_m: float | None = None) -> ResultSummary:
    require_matching_result(case, result)
    # Reject nonfinite edits to mutable result arrays as well as bad lengths.
    result = AnalysisResult.model_validate(result.model_dump())
    uv, xy = np.asarray(result.displacement_m), np.asarray(case.nodes)
    if support_exclusion_distance_m is None:
        support_exclusion_distance_m = float(np.ptp(xy, axis=0).min())*0.1
    band = support_band_mask(case, support_exclusion_distance_m)
    vm = np.asarray(result.element_von_mises_pa)
    node, peak = int(np.linalg.norm(uv, axis=1).argmax()), int(vm.argmax())
    included = np.flatnonzero(~band)
    away = int(included[vm[included].argmax()]) if len(included) else None
    notes = ["Support band uses element centroids and the stated physical distance.",
             "The outside-band value is a reporting filter, not a corrected stress or a design allowable."]
    if band[peak]:
        notes.append("Global peak is in the support band; inspect mesh sensitivity and support idealization. This does not prove a singularity.")
    if away is None:
        notes.append("No elements remain outside the support band; outside-band stress is unavailable.")
    return ResultSummary(case_sha256=result.case_sha256,
                         min_ux_m=float(uv[:, 0].min()), max_ux_m=float(uv[:, 0].max()),
                         min_uy_m=float(uv[:, 1].min()), max_uy_m=float(uv[:, 1].max()),
                         max_abs_ux_m=float(abs(uv[:, 0]).max()), max_abs_uy_m=float(abs(uv[:, 1]).max()),
                         max_displacement_m=float(np.linalg.norm(uv, axis=1).max()),
                         max_displacement_node=node, max_displacement_location_m=tuple(xy[node]),
                         displacement_at_max_node_m=tuple(uv[node]), global_max_von_mises_pa=float(vm[peak]),
                         global_peak_element=peak,
                         global_peak_centroid_m=tuple(xy[np.asarray(case.triangles[peak])].mean(axis=0)),
                         global_peak_in_support_band=bool(band[peak]),
                         support_exclusion_distance_m=support_exclusion_distance_m,
                         excluded_elements=int(band.sum()), included_elements=int((~band).sum()),
                         away_from_supports_max_von_mises_pa=float(vm[away]) if away is not None else None,
                         away_from_supports_peak_element=away, warnings=notes)
