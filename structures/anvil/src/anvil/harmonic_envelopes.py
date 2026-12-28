"""Exact cycle envelopes of peak harmonic vector phasors.

Each node has its own maximizing phase. The peak vector field is not a
simultaneous structural state and must never be used to calculate stress.
"""
import numpy as np

from .models import CaseError


def vector_cycle_envelope(phasors):
    """Return exact peak/minimum/RMS vector magnitudes and a maximizing phase.

    Convention: real(z * exp(+i phase)). Phases lie in [0, pi), since opposite
    vectors have equal norm. Circular/zero trajectories use phase zero with
    phase_unique=False. Scaling avoids overflow in the Gram matrix.
    """
    z = np.asarray(phasors)
    if z.dtype.kind not in "fciu" or z.ndim != 2 or z.shape[1] != 3 or not len(z):
        raise CaseError("Supply a nonempty N by 3 numeric phasor array.")
    if not np.isfinite(z).all():
        raise CaseError("Phasors must be finite.")
    z = z.astype(complex)
    scale = np.maximum(np.max(np.abs(z.real), axis=1), np.max(np.abs(z.imag), axis=1))
    safe = np.where(scale == 0, 1.0, scale)
    # Columns map [cos(phase), sin(phase)] to the physical vector.
    matrix = np.stack((z.real / safe[:, None], -z.imag / safe[:, None]), axis=2)
    _, singular, right = np.linalg.svd(matrix, full_matrices=False)
    unique = (singular[:, 0] - singular[:, 1]) > 1e-12 * singular[:, 0]
    phase = np.mod(np.arctan2(right[:, 0, 1], right[:, 0, 0]), np.pi)
    phase = np.where(unique, phase, 0.0)
    with np.errstate(over="ignore", invalid="ignore"):
        peak = singular[:, 0] * scale
        minimum = singular[:, 1] * scale
        rms = np.hypot(singular[:, 0], singular[:, 1]) * (scale / np.sqrt(2))
        vector = (matrix[:, :, 0] * np.cos(phase)[:, None]
                  + matrix[:, :, 1] * np.sin(phase)[:, None]) * scale[:, None]
        component = np.hypot(z.real, z.imag)
    if not all(np.isfinite(v).all() for v in (peak, minimum, rms, vector, component)):
        raise CaseError("Cycle envelope is not representable in Float64.")
    return dict(peak_magnitude=peak, minimum_magnitude=minimum, rms_magnitude=rms,
                phase_at_peak_rad=phase, phase_unique=unique,
                vector_at_local_peak=vector, component_amplitude=component)


def harmonic_envelope_grid(directory, *, frequency_index=0, expected_report=None):
    """Replay checked evidence and export pointwise cycle envelopes."""
    from .harmonic_fields import _grid_from_loaded
    from .harmonic_archives import read_harmonic_run
    if isinstance(frequency_index, bool) or not isinstance(frequency_index, int):
        raise CaseError("Frequency index must be a zero-based integer.")
    loaded = read_harmonic_run(directory, expected_report=expected_report)
    grid = _grid_from_loaded(loaded, frequency_index, 0.0)
    node_ids = grid.point_data["node_id_zero_based"].copy()
    grid.point_data.clear()
    grid.point_data["node_id_zero_based"] = node_ids
    del grid.field_data["forcing_phase_rad"]
    for name in ("displacement_m", "velocity_m_s", "acceleration_m_s2"):
        for quantity, values in vector_cycle_envelope(loaded["result"][name][frequency_index]).items():
            grid.point_data[name + "_" + quantity] = values.astype(np.uint8) if values.dtype == bool else values
    grid.field_data["field_interpretation"] = [
        "Pointwise cycle envelope; local peak phases differ; NOT a simultaneous physical state"]
    grid.field_data["phase_interval"] = ["[0, pi); nonunique circular/zero phase represented by zero"]
    return grid


def export_harmonic_envelope_vtu(directory, output, *, frequency_index=0, expected_report=None):
    from .harmonic_fields import _publish_grid
    from .eigen_archives import _outside
    target = _outside(directory, output)
    if target.suffix.lower() != ".vtu" or target.exists():
        raise CaseError("Choose a new VTU file outside the harmonic archive.")
    grid = harmonic_envelope_grid(directory, frequency_index=frequency_index, expected_report=expected_report)
    return _publish_grid(grid, target)
