"""Native beam nodal polyline review, without FE interpolation or stress claims."""
import math
import numpy as np

from .beams import beam_reference, validated_beam
from .beam_archives import BeamNodalResult
from .models import CaseError
from .mystran_beams import BEAM_TOLERANCE, compare_beam_nodal


def draw_beam_run(figure, loaded, *, deformation_scale=1):
    if not math.isfinite(deformation_scale) or not 0 <= deformation_scale <= 1e6:
        raise CaseError('Beam deformation scale must be finite and between 0 and 1e6.')
    beam = validated_beam(loaded.beam)
    nodal = BeamNodalResult.model_validate(loaded.nodal.model_dump())
    checks, _ = compare_beam_nodal(beam, nodal.model_dump())
    if max(checks.values()) > BEAM_TOLERANCE:
        raise CaseError('Beam plot data no longer matches a passing benchmark.')
    xy = beam.nodes_m()
    native = xy+np.asarray(nodal.displacement_6dof)[:, :2]*deformation_scale
    reference = xy+np.asarray(beam_reference(beam)['displacement_6dof'])[:, :2]*deformation_scale
    figure.clear(); ax = figure.add_subplot(111)
    ax.plot(*xy.T, color='#94a3b8', label='Undeformed axis')
    ax.plot(*reference.T, '--', color='#d97706', linewidth=2, label='Reference grid polyline')
    ax.plot(*native.T, 'o-', color='#2563eb', markersize=4, label='Native grid polyline')
    ax.scatter(*xy[0], marker='s', color='#0f766e', s=55, label='Clamped root', zorder=5)
    ax.set(xlabel='Global X [m]', ylabel='Global Y [m]', aspect='equal',
           title=f'MYSTRAN {loaded.report["native_version"]} · deformation ×{deformation_scale:g}')
    ax.margins(.15); ax.legend(fontsize=8)
    figure.tight_layout()
    return ax
