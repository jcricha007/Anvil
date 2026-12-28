"""Body identity and unsmoothed integration-point fields, independent of Qt."""

import numpy as np
from .models import CaseError
from .solids import GAUSS, shape


def spatial_data(case, result, scale=1.0):
    if (isinstance(scale, bool) or not isinstance(scale, (int, float))
            or not np.isfinite(scale) or not 0 <= scale <= 1e6):
        raise CaseError("Deformation display scale must be finite, from 0 to 1e6.")
    x, t = np.array(case.mesh.nodes), np.array(case.mesh.tetrahedra)
    u = np.array(result["displacement_m"])
    n = np.array([shape(l)[0] for l in GAUSS])
    ip_x, ip_u = np.einsum("qn,eni->eqi", n, x[t]), np.einsum("qn,eni->eqi", n, u[t])
    return dict(tetrahedra=t, node_reference_m=x, node_display_m=x+scale*u,
                displacement_m=u, displacement_magnitude_m=np.linalg.norm(u, axis=1),
                ip_reference_m=ip_x, ip_displacement_m=ip_u, ip_display_m=ip_x+scale*ip_u,
                ip_stress_pa=np.array(result["ip_stress_pa"]),
                ip_von_mises_pa=np.array(result["ip_von_mises_pa"]),
                body_index=np.array(result["element_body_index"]),
                body_names=[b.name for b in case.bodies],
                material_names=[b.material.name for b in case.bodies],
                bond_nodes=[np.array(b["nodes"]) for b in result["bonds"]],
                bond_names=[b["name"] for b in result["bonds"]], deformation_scale=float(scale))


def scene_meshes(data):
    from types import SimpleNamespace
    from .solid_viewer import solid_grid
    import pyvista as pv

    grid = solid_grid(SimpleNamespace(mesh=SimpleNamespace(
        nodes=data["node_display_m"], tetrahedra=data["tetrahedra"])))
    grid.cell_data["body_index"] = data["body_index"].copy()
    grid.point_data["displacement_magnitude_m"] = data["displacement_magnitude_m"].copy()
    if "temperature_k" in data:
        grid.point_data["temperature_k"] = data["temperature_k"].copy()
    samples = pv.PolyData(data["ip_display_m"].reshape(-1, 3).copy())
    samples["ip_von_mises_pa"] = data["ip_von_mises_pa"].ravel().copy()
    samples["body_index"] = np.repeat(data["body_index"], 4)
    samples["element_zero_based"] = np.repeat(np.arange(grid.n_cells), 4)
    samples["gauss_point_one_based"] = np.tile(np.arange(1, 5), grid.n_cells)
    return grid, samples
