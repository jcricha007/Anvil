"""Immutable thermal review snapshot with reverified exports and optional VTK."""

from copy import deepcopy
import numpy as np
from .thermal_solid_archives import read_thermal_solid_run, export_thermal_solid_csv, export_thermal_solid_vtu


class ThermalSolidReview:
    def __init__(self, directory):
        loaded = read_thermal_solid_run(directory)
        self.directory = loaded["directory"]
        self._case, self._result, self._report = loaded["case"], loaded["result"], loaded["report"]
        self.request_sha256 = self._result["request_sha256"]
        self.warnings = tuple(self._result["warnings"])

    @property
    def bodies(self):
        return deepcopy(self._result["bodies"])

    @property
    def interfaces(self):
        return deepcopy(self._result["interfaces"])

    @property
    def boundaries(self):
        return deepcopy(self._result["boundaries"])

    @property
    def checks(self):
        return [dict(name=k, error=v, limit=self._result["check_limits"][k]) for k,v in self._result["checks"].items()]

    @property
    def element_count(self):
        return len(self._case.mesh.tetrahedra)

    def spatial_data(self):
        r, c = self._result, self._case
        return dict(nodes=np.array(c.mesh.nodes), tetrahedra=np.array(c.mesh.tetrahedra),
            temperature_k=np.array(r["temperature_k"]), ip_position_m=np.array(r["ip_position_m"]),
            ip_temperature_k=np.array(r["ip_temperature_k"]), ip_heat_flux_w_m2=np.array(r["ip_heat_flux_w_m2"]),
            body_index=np.array(r["element_body_index"]), body_names=[b.name for b in c.bodies],
            conductivity_w_mk=[b.conductivity_w_mk for b in c.bodies],
            interface_nodes=[np.array(i["nodes"]) for i in r["interfaces"]])

    def export_csv(self, output):
        return export_thermal_solid_csv(self.directory, output, expected_report=self._report)

    def export_vtu(self, output):
        return export_thermal_solid_vtu(self.directory, output, expected_report=self._report)


def scene_meshes(data):
    from types import SimpleNamespace
    from .solid_viewer import solid_grid
    import pyvista as pv

    grid = solid_grid(SimpleNamespace(mesh=SimpleNamespace(nodes=data["nodes"], tetrahedra=data["tetrahedra"])))
    grid.cell_data["body_index"] = data["body_index"].copy()
    grid.point_data["temperature_k"] = data["temperature_k"].copy()
    samples = pv.PolyData(data["ip_position_m"].reshape(-1,3).copy())
    samples["ip_heat_flux_magnitude_w_m2"] = np.linalg.norm(data["ip_heat_flux_w_m2"],axis=2).ravel()
    samples["body_index"] = np.repeat(data["body_index"],4)
    samples["element_zero_based"] = np.repeat(np.arange(grid.n_cells),4)
    samples["gauss_point_one_based"] = np.tile(np.arange(1,5),grid.n_cells)
    return grid, samples
