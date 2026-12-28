"""Read-only desktop review data, backed by the existing checked archive reader.

No solver is invoked and no editable workbench case is replaced. Exports reopen
the archive through its normal verification gate rather than trusting UI data.
"""

import numpy as np
from .models import CaseError
from .nonlinear_archives import (
    read_nonlinear_run, export_nonlinear_csv, export_nonlinear_vtu,
)


class NonlinearReview:
    def __init__(self, directory):
        loaded = read_nonlinear_run(directory)
        self.directory = loaded["directory"].resolve()
        self._result = loaded["result"]
        self._report = loaded["report"]
        self._case = loaded["case"]
        self.request_sha256 = loaded["report"]["request_sha256"]
        self.warnings = tuple(self._result["warnings"])

    @property
    def increment_count(self):
        return len(self._result["frames"])

    @property
    def node_count(self):
        return len(self._case.mesh.nodes)

    @property
    def element_count(self):
        return len(self._case.mesh.tetrahedra)

    @property
    def default_history_node(self):
        return int(np.argmax(np.linalg.norm(
            self._result["frames"][-1]["displacement_m"], axis=1)))

    def response_history(self, node):
        """Accepted samples only; forces are the whole-model applied resultant."""
        from .solids import applied_forces

        if (isinstance(node, bool) or not isinstance(node, int)
                or not 0 <= node < self.node_count):
            raise CaseError("Choose a mesh node (zero-based).")
        resultant = applied_forces(self._case).sum(axis=0)
        rows = []
        for frame in self._result["frames"]:
            u = np.asarray(frame["displacement_m"][node])
            force = resultant * frame["load_factor"]
            rows.append(dict(
                increment=frame["increment"], load_factor=frame["load_factor"],
                node=node, ux_m=float(u[0]), uy_m=float(u[1]), uz_m=float(u[2]),
                displacement_magnitude_m=float(np.linalg.norm(u)),
                applied_fx_n=float(force[0]), applied_fy_n=float(force[1]),
                applied_fz_n=float(force[2]),
            ))
        return rows

    def spatial_data(self, increment, scale=1.0):
        from .nonlinear_scene import spatial_data

        return spatial_data(self._case, self._frame(increment), scale)

    def _frame(self, increment):
        if (isinstance(increment, bool) or not isinstance(increment, int)
                or not 1 <= increment <= self.increment_count):
            raise CaseError("Choose an accepted increment (one-based).")
        return self._result["frames"][increment - 1]

    def summary(self, increment):
        frame = self._frame(increment)
        return dict(
            increment=frame["increment"], load_factor=frame["load_factor"],
            attempt=frame["attempt"], iterations=frame["iterations"],
            max_displacement_m=float(np.linalg.norm(frame["displacement_m"], axis=1).max()),
            max_ip_von_mises_pa=float(np.max(frame["ip_von_mises_pa"])),
            max_equivalent_plastic_strain=float(np.max(frame["ip_equivalent_plastic_strain"])),
            minimum_deformation_jacobian=frame["minimum_deformation_jacobian"],
            checks=dict(frame["checks"]),
        )

    def convergence(self, increment):
        frame = self._frame(increment)
        return [dict(row) for row in self._result["convergence_history"]
                if row["increment"] == frame["increment"]]

    def iterations(self, increment):
        frame = self._frame(increment)
        return [dict(row) for row in self._result["iteration_history"]
                if row["increment"] == frame["increment"]]

    def export_csv(self, output):
        return export_nonlinear_csv(self.directory, output, expected_report=self._report)

    def export_vtu(self, output, increment):
        self._frame(increment)
        return export_nonlinear_vtu(self.directory, output, increment=increment, expected_report=self._report)
