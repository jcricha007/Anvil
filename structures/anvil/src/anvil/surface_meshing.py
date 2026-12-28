"""Gmsh volume meshing of a single closed, consistently oriented triangle shell."""

import math
from importlib.metadata import version, PackageNotFoundError
import numpy as np
from .models import CaseError


def mesh_surface(surface, mesh_size_m):
    """Called inside the bounded interchange subprocess, never on the UI thread.

    The source triangles define faceted geometry; this does not recover the
    original CAD curvature or repair holes, overlaps, cavities or assemblies.
    """
    from .solid_meshing import _check_mesh_budget
    from .mesh_interchange import normalize_mesh
    from .solids import GAUSS, shape

    if not math.isfinite(mesh_size_m) or not 1e-6 <= mesh_size_m <= 100:
        raise CaseError("Surface mesh size must be finite and between 1e-6 and 100 m.")
    if (
        not surface["watertight"]
        or not surface["winding_consistent"]
        or surface["components"] != 1
        or surface["volume_m3"] <= 0
        or surface["degenerate_triangles"]
        or surface["duplicate_triangles"]
    ):
        raise CaseError(
            "Volume meshing requires one watertight, outward-oriented shell without "
            "degenerate or duplicate triangles. Repair/re-export the surface first."
        )
    points = np.asarray(surface["vertices"])
    triangles = np.asarray(surface["triangles"])
    span = np.ptp(points, axis=0)
    volume = surface["volume_m3"]
    if (
        len(triangles) > 20000
        or min(span) <= 0
        or max(span) / min(span) > 500
        or volume / mesh_size_m**3 > 3500
    ):
        raise CaseError(
            "Surface volume meshing exceeds the initial budget; simplify or increase mesh size."
        )
    try:
        if version("gmsh") != "4.15.2":
            raise CaseError("Surface volume meshing requires gmsh==4.15.2.")
    except PackageNotFoundError as exc:
        raise CaseError(
            "Install ANVIL with .[gmsh,interchange] for surface volume meshing."
        ) from exc
    import gmsh

    gmsh.initialize(["anvil-surface", "-nopopup"], readConfigFiles=False, run=False)
    try:
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.model.add("surface-volume")
        tag = gmsh.model.addDiscreteEntity(2)
        gmsh.model.mesh.addNodes(2, tag, np.arange(1, len(points) + 1), points.ravel())
        gmsh.model.mesh.addElementsByType(tag, 2, [], (triangles + 1).ravel())
        gmsh.model.mesh.classifySurfaces(math.pi / 4, True, True, math.pi)
        gmsh.model.mesh.createGeometry()
        loop = gmsh.model.geo.addSurfaceLoop([t for _, t in gmsh.model.getEntities(2)])
        gmsh.model.geo.addVolume([loop])
        gmsh.model.geo.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMin", mesh_size_m)
        gmsh.option.setNumber("Mesh.MeshSizeMax", mesh_size_m)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        # Straight quadratic edges retain the supplied faceted surface rather
        # than introducing invented CAD curvature at sharp triangle boundaries.
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
        gmsh.model.mesh.generate(3)
        _check_mesh_budget(gmsh)
        # Remove slivers introduced by reconstructing the discrete shell before
        # adding quadratic DOFs. Keep the same solver consistency tolerances.
        gmsh.model.mesh.optimize("Netgen")
        gmsh.model.mesh.setOrder(2)
        _check_mesh_budget(gmsh, quadratic=True)
        tags, coordinates, _ = gmsh.model.mesh.getNodes()
        xyz = np.asarray(coordinates).reshape(-1, 3)
        lookup = {int(t): i for i, t in enumerate(tags)}
        _, _, conn = gmsh.model.mesh.getElements(3)
        t = np.asarray(conn[0]).reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
        used = sorted(set(int(n) for n in t.ravel()))
        compact = {n: i for i, n in enumerate(used)}
        nodes = xyz[[lookup[n] for n in used]]
        cells = np.array([[compact[int(n)] for n in row] for row in t])
        surfaces = []
        for _, entity in gmsh.model.getEntities(2):
            kinds, _, con = gmsh.model.mesh.getElements(2, entity)
            if list(kinds) != [9]:
                raise CaseError("Expected quadratic triangular shell facets.")
            for row in np.asarray(con[0]).reshape(-1, 6):
                surfaces.append((f"face_{entity}", [compact[int(n)] for n in row]))
        mesh = normalize_mesh(
            nodes,
            cells,
            {},
            {},
            {},
            {
                "gmsh_version": version("gmsh"),
                "surface_tags": surfaces,
                "surface_volume_meshed": True,
                "mesh_optimizer": "Gmsh Netgen optimizer",
                "source_surface_volume_m3": volume,
                "mesh_size_m": mesh_size_m,
                "geometry_policy": "faceted input shell; no CAD curvature recovery",
            },
            "m",
        )
        measure = 0.0
        for l in GAUSS:
            _, d = shape(l)
            measure += (
                np.linalg.det(np.einsum("eni,nj->eij", nodes[cells], d)).sum() / 24
            )
        if abs(measure - volume) / volume > 0.02:
            raise CaseError(
                "Volume mesh differs from the input shell volume by more than 2%."
            )
        mesh.provenance["mesh_volume_m3"] = float(measure)
        mesh.provenance["warnings"].append(
            "Surface-derived FE mesh: inspect the faceted geometry, quality and convergence before use."
        )
        return mesh
    finally:
        gmsh.finalize()
