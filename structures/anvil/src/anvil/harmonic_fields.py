"""Common-phase harmonic spatial fields on the undeformed C3D10 reference mesh."""
from pathlib import Path
from uuid import uuid4

import numpy as np

from .eigen_archives import _outside
from .harmonic import physical_field
from .harmonic_archives import read_harmonic_run
from .models import CaseError
from .atomic_exports import publish_exclusive


def harmonic_grid(directory, *, frequency_index=0, phase_rad=0.0, expected_report=None):
    """Replay evidence and select one frequency and one common physical phase.

    Coordinates remain the reference mesh. Vector fields carry physical SI
    displacement, velocity and acceleration, never independent component peaks.
    """
    if isinstance(frequency_index, bool) or not isinstance(frequency_index, int):
        raise CaseError("Frequency index must be a zero-based integer.")
    phase = np.asarray(phase_rad)
    if (phase.ndim != 0 or np.iscomplexobj(phase) or phase.dtype.kind not in 'fiu'
            or not np.isfinite(phase)):
        raise CaseError("Choose one finite real forcing phase in radians.")
    loaded = read_harmonic_run(directory, expected_report=expected_report)
    return _grid_from_loaded(loaded, frequency_index, float(phase))


def _grid_from_loaded(loaded, frequency_index, phase_rad):
    request = loaded['request']
    if not 0 <= frequency_index < len(request.frequencies_hz):
        raise CaseError("Frequency index is outside the archived frequency grid.")
    from .solid_viewer import solid_grid
    grid = solid_grid(request.case)
    for name in ('displacement_m', 'velocity_m_s', 'acceleration_m_s2'):
        value = physical_field(loaded['result'][name][frequency_index], float(phase_rad))
        grid.point_data[name] = value
        # A common-phase magnitude, not the maximum vector length over a cycle.
        with np.errstate(over='ignore'):
            magnitude = np.hypot.reduce(value, axis=1)
        if not np.isfinite(magnitude).all():
            raise CaseError('Physical vector magnitude is not representable.')
        grid.point_data[name + '_magnitude_at_phase'] = magnitude
    grid.field_data['frequency_hz'] = [request.frequencies_hz[frequency_index]]
    grid.field_data['frequency_index_zero_based'] = [frequency_index]
    grid.field_data['forcing_phase_rad'] = [float(phase_rad)]
    grid.field_data['geometry_reference'] = ['undeformed reference mesh; physical SI vector fields']
    grid.field_data['phasor_convention'] = ['peak; real(F exp(+i omega t))']
    grid.field_data['native_harmonic_executed'] = np.array([0], dtype=np.uint8)
    for key in ('request_sha256', 'eigen_request_sha256', 'executable_sha256', 'eigen_manifest_sha256', 'provenance'):
        grid.field_data[key] = [loaded['report'][key]]
    return grid


def export_harmonic_vtu(directory, output, *, frequency_index=0, phase_rad=0.0,
                        expected_report=None):
    """Export a new VTU outside the immutable archive, with exclusive publication."""
    target = _outside(directory, output)
    if target.suffix.lower() != '.vtu' or target.exists():
        raise CaseError("Choose a new VTU file outside the harmonic archive.")
    grid = harmonic_grid(directory, frequency_index=frequency_index, phase_rad=phase_rad,
                         expected_report=expected_report)
    return _publish_grid(grid, target)


def _publish_grid(grid, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.parent / ('.harmonic-field-' + uuid4().hex + '.vtu')
    try:
        grid.save(stage)
        publish_exclusive(stage, target)
    finally:
        stage.unlink(missing_ok=True)
    return target
