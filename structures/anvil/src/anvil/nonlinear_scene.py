"""Nonlinear display geometry and physical samples, independent of Qt/VTK.

Geometry uses the C3D10 shape functions at the native four quadrature points.
Visual exaggeration never enters displacement, stress, plastic strain or det(F).
"""

import numpy as np
from .models import CaseError
from .solids import GAUSS, shape


def spatial_data(case, frame, scale=1.0):
    if (isinstance(scale, bool) or not isinstance(scale, (int, float))
            or not np.isfinite(scale) or not 0 <= scale <= 1e6):
        raise CaseError("Deformation display scale must be finite, from 0 to 1e6.")
    x = np.array(case.mesh.nodes, dtype=float)
    cells = np.array(case.mesh.tetrahedra, dtype=int)
    u = np.array(frame["displacement_m"], dtype=float)
    shapes, derivatives = zip(*(shape(l) for l in GAUSS))
    n, d = np.asarray(shapes), np.asarray(derivatives)
    ip_x = np.einsum("qn,eni->eqi", n, x[cells])
    ip_u = np.einsum("qn,eni->eqi", n, u[cells])
    reference_jac = np.einsum("eni,qnj->eqij", x[cells], d)
    gradients = np.einsum("qni,eqij->eqnj", d, np.linalg.inv(reference_jac))
    deformation = np.eye(3) + np.einsum("eni,eqnj->eqij", u[cells], gradients)
    return dict(
        increment=frame["increment"], load_factor=frame["load_factor"],
        deformation_scale=float(scale), tetrahedra=cells,
        node_reference_m=x, node_display_m=x + scale * u,
        displacement_m=u, displacement_magnitude_m=np.linalg.norm(u, axis=1),
        ip_reference_m=ip_x, ip_displacement_m=ip_u, ip_display_m=ip_x + scale * ip_u,
        ip_stress_pa=np.array(frame["ip_stress_pa"], dtype=float),
        ip_von_mises_pa=np.array(frame["ip_von_mises_pa"], dtype=float),
        ip_equivalent_plastic_strain=np.array(frame["ip_equivalent_plastic_strain"], dtype=float),
        ip_deformation_jacobian=np.linalg.det(deformation),
    )


def scene_meshes(data):
    """Optional VTK adapter; IP fields remain a separate unsmoothed point cloud."""
    from types import SimpleNamespace
    from .solid_viewer import solid_grid
    import pyvista as pv

    mesh = SimpleNamespace(nodes=data["node_display_m"], tetrahedra=data["tetrahedra"])
    grid = solid_grid(SimpleNamespace(mesh=mesh))
    grid.point_data["displacement_magnitude_m"] = data["displacement_magnitude_m"].copy()
    for j, axis in enumerate("xyz"):
        grid.point_data[f"u{axis}_m"] = data["displacement_m"][:, j].copy()
    grid.cell_data["minimum_ip_det_F"] = data["ip_deformation_jacobian"].min(axis=1)
    samples = pv.PolyData(data["ip_display_m"].reshape(-1, 3).copy())
    samples["element_zero_based"] = np.repeat(np.arange(grid.n_cells), 4)
    samples["gauss_point_one_based"] = np.tile(np.arange(1, 5), grid.n_cells)
    for key in ("ip_von_mises_pa", "ip_equivalent_plastic_strain", "ip_deformation_jacobian"):
        samples[key] = data[key].ravel().copy()
    for item in (grid, samples):
        item.field_data["increment"] = [data["increment"]]
        item.field_data["load_factor"] = [data["load_factor"]]
        item.field_data["deformation_scale"] = [data["deformation_scale"]]
    return grid, samples
