"""Reuse a host-selected, design-bound WHISPER run without importing the host."""
from hashlib import sha256
from pathlib import Path

from .beam_archives import _bytes
from .fitted_case import digest
from .fitted_handoff import fingerprint


def _stamp(window, source):
    step = getattr(window, "_skyfall_source_path", None)
    mesh = getattr(window, "mesh", None)
    if (not step or mesh is None or getattr(window, "_skyfall_linked_mesh", None) is not mesh
            or window.geometry_dirty or window.value("units") != "mm" or window.value("step") != step):
        raise ValueError("Regenerate the linked HELIX volume mesh in mm and resend WHISPER evidence.")
    if (not isinstance(source, dict) or not all(isinstance(source.get(k), str) and source[k].strip()
            for k in ("id", "revision", "evidence")) or not isinstance(source.get("domains"), dict)
            or not source["domains"].get("geometry")):
        raise ValueError("Select a captured WHISPER result for the active design.")
    folder = Path(source["evidence"])
    if not folder.is_absolute() or str(folder).startswith(("\\\\", "//")) or not folder.is_dir():
        raise ValueError("Reopen the original local WHISPER evidence directory.")
    # Detect a new valid run replacing the old one at the same path. The solver
    # still performs full reader, convergence and packet checks in its worker.
    receipts = {}
    for name in ("pressure.json", "execution.json", "receipt.json", "whisper-evidence.json"):
        if (folder/name).is_file():
            receipts[name] = sha256(_bytes(folder/name, 64*1024**2)).hexdigest()
    if not receipts:
        raise ValueError("No completed WHISPER evidence or pressure bundle in the linked folder.")
    return mesh, fingerprint(Path(step).absolute()), digest([source, receipts])


def remember(window, source):
    if not source or getattr(window, "_skyfall_design_bridge", None):
        return None
    try:
        return _stamp(window, source)
    except (AttributeError, ValueError, TypeError, OSError):
        # Keep ordinary solid review available without a paired structural kit.
        return None


def current_pressure(window, link):
    bridge = getattr(window, "_skyfall_design_bridge", None)
    if bridge is not None:
        return bridge._pressure_candidate()
    dialog = getattr(window, "_skyfall_pressure_dialog", None)
    snapshot = getattr(dialog, "installed_pressure_link", None)
    if not snapshot:
        raise ValueError("Send the WHISPER result to this HELIX volume in VALINOR first, or choose evidence manually.")
    source = dialog.captured_source()
    mesh, geometry, identity = _stamp(window, source)
    if snapshot[0] is not mesh or snapshot[1] != geometry or geometry != link or snapshot[2] != identity:
        raise ValueError("Linked mesh, HELIX assembly or WHISPER run changed. Resend the result.")
    return dict(source, installed_evidence_sha256=identity)
