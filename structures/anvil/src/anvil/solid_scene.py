"""UI-independent exterior-face mapping shared by 3D renderers and selection."""

import numpy as np
from .solids import FACES


def exterior_faces(mesh):
    candidates = {}
    for e, row in enumerate(mesh.tetrahedra):
        for f, local in enumerate(FACES, 1):
            ids = tuple(row[i] for i in local)
            candidates.setdefault(tuple(sorted(ids[:3])), []).append((e, f, ids))
    return [items[0] for items in candidates.values() if len(items) == 1]


def surface_grid(mesh, result=None, scale=0.0):
    import pyvista as pv

    points = np.asarray(mesh.nodes, float).copy()
    if result is not None:
        points += float(scale) * np.asarray(result["displacement_m"])
    triangles = []
    elements = []
    faces = []
    for e, f, ids in exterior_faces(mesh):
        # Tessellate each quadratic face at its true corner and mid-edge nodes.
        for local in [(0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5)]:
            triangles.append([3, *[ids[j] for j in local]])
            elements.append(e)
            faces.append(f)
    surface = pv.PolyData(points, np.asarray(triangles).ravel())
    surface.cell_data["solid_element_id"] = elements
    surface.cell_data["solid_face_number"] = faces
    if result is not None:
        u = np.asarray(result["displacement_m"])
        surface["displacement_magnitude_m"] = np.linalg.norm(u, axis=1)
        for j, label in enumerate("xyz"):
            surface[f"u{label}_m"] = u[:, j]
        for j, label in enumerate(["xx", "yy", "zz", "xy", "yz", "zx"]):
            surface[f"nodal_s{label}_pa"] = np.asarray(result["nodal_stress_pa"])[:, j]
        surface["nodal_von_mises_pa"] = result["nodal_von_mises_pa"]
        for j, label in enumerate(["max", "mid", "min"]):
            surface[f"nodal_principal_{label}_pa"] = np.asarray(
                result["nodal_principal_pa"]
            )[:, j]
        surface.cell_data["ip_peak_von_mises_pa"] = np.max(
            result["ip_von_mises_pa"], axis=1
        )[elements]
        for name, values in result.get("print_strength", {}).get("element_peaks", {}).items():
            surface.cell_data[name] = np.asarray(values)[elements]
    return surface


def region_surface(surface, mesh, name):
    pairs = set(mesh.face_regions[name])
    e = surface.cell_data["solid_element_id"]
    f = surface.cell_data["solid_face_number"]
    return surface.extract_cells(
        [i for i, pair in enumerate(zip(e, f)) if pair in pairs]
    ).extract_surface(algorithm="dataset_surface")


def picked_region(mesh, element, face):
    names = [
        name
        for name, group in mesh.face_regions.items()
        if (int(element), int(face)) in group
    ]
    return next(
        (name for name in names if name.startswith("face_")),
        names[0] if names else None,
    )
