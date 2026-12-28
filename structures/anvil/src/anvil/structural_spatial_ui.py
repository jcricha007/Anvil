"""Physical displacement and unaveraged element IP maxima for a checked case."""

import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor
from .structural_project_runs import displacement_grid


class DisplacementSpatialWindow(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        self._closed = False
        self.loaded = loaded
        self.setWindowTitle("ANVIL | Checked displacement-controlled spatial results")
        self.resize(1100, 800)
        layout = Q.QVBoxLayout(self)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        self.field = Q.QComboBox()
        self.field.addItems(
            [
                "Displacement magnitude [m]",
                "Max integration-point von Mises [Pa]",
                "Reaction magnitude [N]",
            ]
        )
        controls.addWidget(self.field)
        controls.addWidget(Q.QLabel("Display deformation scale"))
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 1e6)
        self.scale.setDecimals(3)
        self.scale.setValue(1)
        controls.addWidget(self.scale)
        fit = Q.QPushButton("Fit / iso")
        controls.addWidget(fit)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        layout.addWidget(self.plotter.interactor, 1)
        self.caption = Q.QLabel()
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        self.field.currentIndexChanged.connect(self.draw)
        self.scale.valueChanged.connect(self.draw)
        fit.clicked.connect(self.fit)
        self.draw()
        self.fit()

    def draw(self):
        grid = displacement_grid(self.loaded)
        r = self.loaded["result"]
        grid.points = np.asarray(
            self.loaded["case"].mesh.nodes
        ) + self.scale.value() * np.asarray(r["displacement_m"])
        field = self.field.currentIndex()
        label = self.field.currentText()
        if field == 1:
            grid.cell_data[label] = np.max(np.asarray(r["ip_von_mises_pa"]), axis=1)
        else:
            grid.point_data[label] = np.linalg.norm(
                r["displacement_m"] if field == 0 else r["reaction_n"], axis=1
            )
        camera = self.plotter.camera_position
        had = bool(self.plotter.actors)
        self.plotter.clear()
        self.grid = grid
        values = np.asarray(
            grid.cell_data[label] if field == 1 else grid.point_data[label]
        )
        low, high = float(values.min()), float(values.max())
        span = high - low
        options = dict(
            scalars=label,
            show_edges=True,
            preference="cell" if field == 1 else "point",
            scalar_bar_args={"color": "white"},
        )
        notice = f"Range: {low:.9g}–{high:.9g}; span {span:.6g}. "
        if span <= 1e-9 * max(abs(low), abs(high), 1e-300):
            middle = low + span / 2
            pad = max(abs(middle) * 1e-6, 1e-12)
            options.update(
                cmap=["#41b6c4"],
                n_colors=1,
                clim=(middle - pad, middle + pad),
                annotations={middle: f"{middle:.9g}"},
            )
            options["scalar_bar_args"]["n_labels"] = 0
            notice = f"Uniform at display precision: {middle:.9g}; span {span:.6g}. "
        self.plot_options = options
        self.plotter.add_mesh(grid, **options)
        self.plotter.set_background("#10212b")
        self.plotter.add_axes()
        if had:
            self.plotter.camera_position = camera
        self.plotter.render()
        self.caption.setText(
            notice
            + "Physical fields remain unchanged by display scale. Stress colors show each element's maximum of four unaveraged IP values; all four are retained in VTU. Reactions are actuator/support forces on the model."
        )

    def fit(self):
        self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.plotter.render()

    def done(self, result):
        # Escape and accept/reject bypass closeEvent in QDialog. Release the
        # native renderer through the common completion path, exactly once.
        if not self._closed:
            self._closed = True
            self.plotter.close()
        super().done(result)
