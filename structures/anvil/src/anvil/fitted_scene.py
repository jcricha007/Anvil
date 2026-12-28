"""Pinned HELIX display surfaces and per-member loads in the installed frame."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import numpy as np

from .beam_archives import _bytes
from .fitted_elasticity import wrench


def surfaces(folder, kit):
    pin = kit.get("surface_sha256")
    if not pin:
        return {}
    raw = _bytes(Path(folder)/"preview.npz", 48*1024**2)
    if sha256(raw).hexdigest() != pin:
        raise ValueError("HELIX preview changed. Export the complete kit again.")
    names = {p["name"]+".npy" for p in kit["parts"]}
    result = {}
    with ZipFile(BytesIO(raw)) as files:
        items = files.infolist()
        if (len(items) != len(names) or set(files.namelist()) != names or
                sum(f.file_size for f in items) > 32*1024**2):
            raise ValueError("Unexpected HELIX preview inventory or size.")
        total = 0
        for entry in items:
            if entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise ValueError("Unsupported HELIX preview compression.")
            stream = BytesIO(files.read(entry))
            if np.lib.format.read_magic(stream) != (1, 0):
                raise ValueError("Expected NPY 1.0 surface data.")
            shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
            if (fortran or dtype != np.float32 or len(shape) != 3 or shape[1:] != (3, 3)
                    or not 0 < shape[0] <= 800000-total or entry.file_size-stream.tell() != 36*shape[0]):
                raise ValueError("Invalid triangle array in the HELIX preview.")
            points = np.frombuffer(stream.read(), dtype=dtype).reshape(-1, 3)
            if not np.isfinite(points).all():
                raise ValueError("Nonfinite HELIX display coordinates.")
            total += shape[0]
            result[entry.filename[:-4]] = points
    return result


def member_loads(x, bodies, forces, fixed, origin):
    """Record all nodal contributions once. Sample only the restraint markers."""
    members = {}
    for b in bodies:
        sl = slice(b["start"], b["end"])
        ids = fixed[(fixed >= sl.start) & (fixed < sl.stop)]
        marks = ids[np.linspace(0, len(ids)-1, min(80, len(ids)), dtype=int)]
        members[b["name"]] = dict(applied=wrench(x[sl], forces[sl], origin),
            centre_m=x[sl].mean(axis=0).tolist(), fixed_count=len(ids), fixed_sample=marks.tolist())
    return members


def vectors(members, key, chosen=None):
    rows = [r for name, r in members.items() if (not chosen or chosen == name) and key in r]
    if not rows:
        return np.empty((0, 3)), np.empty((0, 3)), 0.
    forces = np.array([r[key]["force_n"] for r in rows], dtype=float)
    scale = np.linalg.norm(forces, axis=1)
    keep = scale > 0
    points = np.array([r["centre_m"] for r in rows])
    return points[keep], forces[keep], float(scale.max())
