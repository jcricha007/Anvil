"""Solver-free, global-XY element inspection of unsmoothed TRI3 results."""
import math
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt

from .models import AnalysisCase, AnalysisResult, CaseError, Record
from .reporting import require_matching_result

# Attribute, component, SI-to-display factor, colorbar label. Shear strain is
# engineering gamma_xy, while the stress shear component is tensor tau_xy.
ELEMENT_COMPONENT_FIELDS = {
    'Stress XX': ('element_stress_pa', 0, 1e-6, 'Element σxx [MPa]'),
    'Stress YY': ('element_stress_pa', 1, 1e-6, 'Element σyy [MPa]'),
    'Shear stress XY': ('element_stress_pa', 2, 1e-6, 'Element τxy [MPa]'),
    'Strain XX': ('element_strain', 0, 1e6, 'Element εxx [µstrain]'),
    'Strain YY': ('element_strain', 1, 1e6, 'Element εyy [µstrain]'),
    'Engineering shear strain XY': ('element_strain', 2, 1e6, 'Element γxy [µstrain]'),
}


class ElementProbe(Record):
    schema_version: Literal['1.0'] = '1.0'
    units: Literal['SI'] = 'SI'
    coordinate_frame: Literal['global_XY'] = 'global_XY'
    strain_convention: Literal['engineering_gamma_xy'] = 'engineering_gamma_xy'
    case_sha256: str
    backend: str
    backend_version: str
    element_id: StrictInt = Field(ge=0)
    node_ids: tuple[StrictInt, StrictInt, StrictInt]
    centroid_m: tuple[FiniteFloat, FiniteFloat]
    area_m2: FiniteFloat = Field(gt=0)
    thickness_m: FiniteFloat = Field(gt=0)
    stress_xx_pa: FiniteFloat
    stress_yy_pa: FiniteFloat
    shear_xy_pa: FiniteFloat
    strain_xx: FiniteFloat
    strain_yy: FiniteFloat
    engineering_shear_xy: FiniteFloat
    von_mises_pa: FiniteFloat
    nodal_displacement_m: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=3, max_length=3)


def _validated(case, result=None):
    case = AnalysisCase.model_validate(case.model_dump())
    if result is not None:
        result = AnalysisResult.model_validate(result.model_dump())
        require_matching_result(case, result)
    return case, result


def probe_element(case: AnalysisCase, result: AnalysisResult, element_id: int) -> ElementProbe:
    """Read a zero-based case element ID; never solve or average neighboring fields."""
    if result is None:
        raise CaseError("Element probing requires a solved result.")
    case, result = _validated(case, result)
    if type(element_id) is not int or not 0 <= element_id < len(case.triangles):
        raise CaseError(f'Element ID must be an integer from 0 to {len(case.triangles)-1}.')
    ids = case.triangles[element_id]
    p = np.asarray(case.nodes)[list(ids)]
    a, b = p[1]-p[0], p[2]-p[0]
    stress, strain = result.element_stress_pa[element_id], result.element_strain[element_id]
    return ElementProbe(case_sha256=result.case_sha256, backend=result.backend, backend_version=result.backend_version,
        element_id=element_id, node_ids=ids, centroid_m=p.mean(axis=0).tolist(),
        area_m2=float((a[0]*b[1]-a[1]*b[0])/2), thickness_m=case.thickness_m,
        stress_xx_pa=stress[0], stress_yy_pa=stress[1], shear_xy_pa=stress[2],
        strain_xx=strain[0], strain_yy=strain[1], engineering_shear_xy=strain[2],
        von_mises_pa=result.element_von_mises_pa[element_id],
        nodal_displacement_m=[result.displacement_m[i] for i in ids])


def locate_element(case: AnalysisCase, point_m, *, result: AnalysisResult | None = None,
                   deformation_scale: float = 0) -> int | None:
    """Hit-test reference or displayed coordinates; boundary ties use lowest ID.

    Deformed meshes can overlap or fold at exaggerated display scales. All
    noncollapsed displayed triangles are tested, with the same lowest-ID rule.
    This is a view selection, not material-point interpolation or remeshing.
    """
    case, result = _validated(case, result)
    point = np.asarray(point_m, dtype=float)
    if point.shape != (2,) or not np.isfinite(point).all():
        raise CaseError('Probe point must contain two finite coordinates in metres.')
    if not math.isfinite(deformation_scale) or deformation_scale < 0:
        raise CaseError('Probe deformation scale must be finite and nonnegative.')
    if result is None and deformation_scale != 0:
        raise CaseError('A deformed probe view requires a matching result.')
    xy = np.asarray(case.nodes)
    with np.errstate(over='ignore', invalid='ignore'):
        if result is not None:
            xy = xy + deformation_scale*np.asarray(result.displacement_m)
        p = xy[np.asarray(case.triangles)]
        a, b, delta = p[:, 1]-p[:, 0], p[:, 2]-p[:, 0], point-p[:, 0]
        det = a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0]
    if not np.isfinite(p).all() or not np.isfinite(det).all() or not np.isfinite(delta).all():
        raise CaseError('Probe display coordinates exceed the finite range.')
    usable = det != 0
    u, v = np.full(len(p), np.inf), np.full(len(p), np.inf)
    with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
        u[usable] = (delta[usable, 0]*b[usable, 1]-delta[usable, 1]*b[usable, 0])/det[usable]
        v[usable] = (a[usable, 0]*delta[usable, 1]-a[usable, 1]*delta[usable, 0])/det[usable]
    tolerance = 64*np.finfo(float).eps
    hits = np.flatnonzero(usable & (u >= -tolerance) & (v >= -tolerance) & (u+v <= 1+tolerance))
    return int(hits[0]) if hits.size else None
