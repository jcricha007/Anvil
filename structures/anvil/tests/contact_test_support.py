"""Small deterministic C3D10 blocks for contract tests and recorded qualification."""

from itertools import permutations, product
import numpy as np
from anvil.solids import SolidMesh, EDGES, FACES


def box_mesh(divisions=1):
    coordinates = []
    lookup = {}
    cells = []

    def node(v):
        key = tuple(round(float(x), 12) for x in v)
        if key not in lookup:
            lookup[key] = len(coordinates)
            coordinates.append(key)
        return lookup[key]

    delta = np.array([0.04, 0.02, 0.02]) / divisions
    for base in product(range(divisions), repeat=3):
        base = np.array(base) * delta
        for axes in permutations(range(3)):
            points = [base.copy()]
            p = base.copy()
            for axis in axes:
                p = p.copy()
                p[axis] += delta[axis]
                points.append(p)
            if np.linalg.det(np.array(points[1:]) - points[0]) < 0:
                points[1], points[2] = points[2], points[1]
            row = [node(p) for p in points]
            row += [node((points[i] + points[j]) / 2) for i, j in EDGES]
            cells.append(row)
    groups = {name: [] for name in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")}
    x = np.array(coordinates)
    for e, row in enumerate(cells):
        for face, local in enumerate(FACES, 1):
            pts = x[np.array(row)[list(local)]]
            for axis, extent in enumerate([0.04, 0.02, 0.02]):
                for suffix, value in [("min", 0), ("max", extent)]:
                    if np.allclose(pts[:, axis], value, atol=1e-12, rtol=0):
                        groups["xyz"[axis] + suffix].append((e, face))
    return SolidMesh(
        nodes=coordinates,
        tetrahedra=cells,
        face_regions=groups,
        provenance=dict(
            source="deterministic subdivided box, six tetrahedra per cube; quadratic edge midpoints"
        ),
    )
