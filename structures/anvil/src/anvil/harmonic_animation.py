"""Portable ParaView physical-time series for one reconstructed harmonic cycle."""
from pathlib import Path
from uuid import uuid4
import xml.etree.ElementTree as ET

import numpy as np

from .eigen_archives import _outside
from .harmonic_archives import read_harmonic_run
from .harmonic_fields import _grid_from_loaded
from .models import CaseError
from .atomic_exports import publish_exclusive

MAX_NODE_FRAMES = 2_000_000
MAX_SERIES_BYTES = 512 * 1024 * 1024


def export_harmonic_cycle(directory, output, *, frequency_index=0, intervals=32,
                          expected_report=None):
    """Export intervals+1 common-phase frames spanning t=0 through one period.

    The PVD is published exclusively only after every VTU is complete. Keep its
    uniquely named sibling frames directory when moving/copying the collection.
    This is steady periodic reconstruction, not transient integration.
    """
    if isinstance(intervals, bool) or not isinstance(intervals, int) or not 4 <= intervals <= 120:
        raise CaseError("Cycle intervals must be an integer between 4 and 120.")
    if isinstance(frequency_index, bool) or not isinstance(frequency_index, int):
        raise CaseError("Frequency index must be a zero-based integer.")
    target = _outside(directory, output)
    if target.suffix.lower() != ".pvd" or target.exists():
        raise CaseError("Choose a new PVD file outside the harmonic archive.")
    loaded = read_harmonic_run(directory, expected_report=expected_report)
    request = loaded["request"]
    if not 0 <= frequency_index < len(request.frequencies_hz):
        raise CaseError("Frequency index is outside the archived frequency grid.")
    if len(request.case.mesh.nodes) * (intervals+1) > MAX_NODE_FRAMES:
        raise CaseError("Cycle export exceeds its node-frame budget.")
    frequency = request.frequencies_hz[frequency_index]
    period = 1.0 / frequency
    if not np.isfinite(period):
        raise CaseError("Cycle period is not representable.")
    times = np.linspace(0, period, intervals+1)
    if not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
        raise CaseError("Cycle time coordinates are not representable.")
    target.parent.mkdir(parents=True, exist_ok=True)
    frames = target.parent / ("harmonic-frames-" + uuid4().hex)
    frames.mkdir()  # Exclusive ownership; never reuse another export directory.
    written = []
    published = False
    try:
        root = ET.Element("VTKFile", type="Collection", version="0.1", byte_order="LittleEndian")
        collection = ET.SubElement(root, "Collection")
        size = 0
        for index, time_s in enumerate(times):
            phase = 2*np.pi*index/intervals
            grid = _grid_from_loaded(loaded, frequency_index, phase)
            grid.field_data["time_s"] = [float(time_s)]
            grid.field_data["period_s"] = [period]
            grid.field_data["temporal_interpretation"] = [
                "Steady periodic reconstruction; not a transient initial-value solve"]
            frame = frames / f"frame-{index:04d}.vtu"
            written.append(frame)
            grid.save(frame)
            size += frame.stat().st_size
            if size > MAX_SERIES_BYTES:
                raise CaseError("Cycle export exceeds its byte budget.")
            ET.SubElement(collection, "DataSet", timestep=format(float(time_s), ".17g"),
                          group="", part="0", file=frame.relative_to(target.parent).as_posix())
        stage = frames / "collection.pvd"
        written.append(stage)
        ET.ElementTree(root).write(stage, encoding="utf-8", xml_declaration=True)
        # Existing outputs, including racing writers, are never overwritten.
        publish_exclusive(stage, target)
        published = True
        stage.unlink(missing_ok=True)
        return target
    finally:
        if not published:
            for path in written:
                path.unlink(missing_ok=True)
            frames.rmdir()
