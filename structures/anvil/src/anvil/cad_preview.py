"""Tessellate the inspected SI geometry for display only, never for solving."""
from pathlib import Path
import json
import struct

import numpy as np


MAX_BODIES = 128
MAX_FACES = 50_000
MAX_TRIANGLES = 500_000
# Gmsh 4.15.2 emits a binary STL block per CAD face, keyed by entity tag.
_HEADER = struct.Struct("<80sI")
_FACET = np.dtype([("normal", "<f4", 3), ("xyz", "<f4", (3, 3)), ("attr", "<u2")])


def export_preview(gmsh, folder, info):
    """Run inside the same isolated Gmsh process as the body inspection."""
    if info["body_count"] > MAX_BODIES or info["surface_count"] > MAX_FACES:
        raise ValueError("Too many CAD entities for the interactive preview.")
    groups = {}
    for body in info["bodies"]:
        boundary = gmsh.model.getBoundary([(3, body["tag"])], oriented=False)
        groups[body["index"]] = [tag for _, tag in boundary]
    # Retain open faces for visual review, without making them selectable solids.
    assigned = {tag for tags in groups.values() for tag in tags}
    loose = [tag for _, tag in gmsh.model.getEntities(2) if tag not in assigned]
    if loose:
        groups[-1] = loose
    gmsh.option.setNumber("Mesh.Binary", 1)
    gmsh.option.setNumber("Mesh.StlOneSolidPerSurface", 1)
    gmsh.write(str(folder / "preview.stl"))
    (folder / "preview.json").write_text(json.dumps(groups), encoding="ascii")


def read_preview(folder, info):
    """Read bounded, worker-produced blocks on the background thread."""
    folder = Path(folder)
    failure = folder / "preview-error.txt"
    if failure.exists():
        raise ValueError(failure.read_text(encoding="utf-8")[:300])
    manifest = folder / "preview.json"
    if manifest.stat().st_size > 4 * 1024**2:
        raise ValueError("CAD preview index is too large.")
    groups = json.loads(manifest.read_text(encoding="ascii"))
    indices = set(range(info["body_count"]))
    if (not groups or len(groups) > MAX_BODIES + 1
            or {int(i) for i in groups} - {-1} != indices):
        raise ValueError("CAD preview body identities do not match inspection.")
    faces = {}
    count = 0
    with (folder / "preview.stl").open("rb") as stream:
        while header := stream.read(_HEADER.size):
            label, size = _HEADER.unpack(header)
            name = label.partition(b"\0")[0]
            tag = int(name.removeprefix(b"Gmsh Surface "))
            if not name.startswith(b"Gmsh Surface ") or tag in faces or not size:
                raise ValueError("Invalid CAD preview face.")
            count += size
            if count > MAX_TRIANGLES or len(faces) >= MAX_FACES:
                raise ValueError("CAD preview exceeds the interactive display budget.")
            data = stream.read(size * _FACET.itemsize)
            xyz = np.frombuffer(data, dtype=_FACET, count=size)["xyz"]
            if not np.isfinite(xyz).all():
                raise ValueError("Non-finite CAD preview vertices.")
            faces[tag] = xyz
    if set(faces) != {tag for tags in groups.values() for tag in tags}:
        raise ValueError("Incomplete CAD preview. Check the imported surfaces.")
    # Shared faces can belong to more than one body. Bound duplicated storage too.
    if sum(len(faces[tag]) for tags in groups.values() for tag in tags) > MAX_TRIANGLES:
        raise ValueError("Too many shared CAD triangles to display.")
    return {int(i): display_geometry([faces[tag] for tag in tags]) for i, tags in groups.items()}


def display_geometry(patches):
    """Weld within each CAD face only. Keep its perimeter, not interior diagonals."""
    vertices, cells, outlines = [], [], []
    offset = 0
    for patch in patches:
        points, inverse = np.unique(patch.reshape(-1, 3), axis=0, return_inverse=True)
        triangles = inverse.reshape(-1, 3) + offset
        edges = triangles[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
        edges.sort(axis=1)
        pairs, counts = np.unique(edges, axis=0, return_counts=True)
        vertices.append(points)
        cells.append(triangles)
        outlines.append(pairs[counts == 1])
        offset += len(points)
    return np.concatenate(vertices), np.concatenate(cells), np.concatenate(outlines)
