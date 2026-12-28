"""Optional Qt/VTK view of an already checked nonlinear archive snapshot."""

import numpy as np
from PySide6 import QtWidgets as Q
from pyvistaqt import QtInteractor
from .nonlinear_scene import scene_meshes


class NonlinearSpatialPanel(Q.QWidget):
    def __init__(self, review, increment, parent=None):
        super().__init__(parent)
        self.review, self.increment = review, increment
        self._drawn = self._closed = False
        layout = Q.QVBoxLayout(self)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        self.field = Q.QComboBox()
        for label, key in [
            ("Displacement magnitude [m]", "displacement_magnitude_m"),
            ("Ux [m]", "ux_m"), ("Uy [m]", "uy_m"), ("Uz [m]", "uz_m"),
            ("Unaveraged IP von Mises [Pa]", "ip_von_mises_pa"),
            ("Unaveraged IP equivalent plastic strain", "ip_equivalent_plastic_strain"),
            ("Element minimum IP det(F)", "minimum_ip_det_F"),
        ]:
            self.field.addItem(label, key)
        controls.addWidget(self.field)
        controls.addWidget(Q.QLabel("Deformation scale (display only)"))
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 1e6)
        self.scale.setDecimals(3)
        self.scale.setValue(1.0)
        controls.addWidget(self.scale)
        fit = Q.QPushButton("Fit / iso")
        controls.addWidget(fit)
        self.notice = Q.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        layout.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#10212c")
        probes = Q.QHBoxLayout()
        layout.addLayout(probes)
        probes.addWidget(Q.QLabel("Probe element (zero-based)"))
        self.element = Q.QSpinBox()
        self.element.setRange(0, review.element_count - 1)
        probes.addWidget(self.element)
        probes.addWidget(Q.QLabel("Gauss point (one-based)"))
        self.gauss = Q.QSpinBox()
        self.gauss.setRange(1, 4)
        probes.addWidget(self.gauss)
        self.probe = Q.QPlainTextEdit()
        self.probe.setReadOnly(True)
        self.probe.setMaximumHeight(125)
        layout.addWidget(self.probe)
        self.field.currentIndexChanged.connect(self.redraw)
        self.scale.valueChanged.connect(self.redraw)
        self.element.valueChanged.connect(self.show_probe)
        self.gauss.valueChanged.connect(self.show_probe)
        fit.clicked.connect(self.fit)
        try:
            self.redraw()
        except Exception:
            self.plotter.close()
            self._closed = True
            raise

    def fit(self):
        self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.plotter.render()

    def set_increment(self, increment):
        self.increment = increment
        self.redraw()

    def redraw(self, *_):
        if self._closed:
            return
        self.data = self.review.spatial_data(self.increment, self.scale.value())
        grid, samples = scene_meshes(self.data)
        camera = self.plotter.camera_position if self._drawn else None
        self.plotter.clear()
        self.plotter.add_axes()
        key = self.field.currentData()
        if key.startswith("ip_"):
            self.plotter.add_mesh(grid, style="wireframe", color="#90a7b5", opacity=0.18, name="geometry")
            self.plotter.add_mesh(samples, scalars=key, cmap="turbo", point_size=9,
                                  render_points_as_spheres=True, name="field",
                                  scalar_bar_args={"title": self.field.currentText()})
            location = "Markers: four unaveraged integration points per element; no nodal stress smoothing."
        else:
            self.plotter.add_mesh(grid, scalars=key, show_edges=True, cmap="turbo", name="field",
                                  preference="cell" if key == "minimum_ip_det_F" else "point",
                                  scalar_bar_args={"title": self.field.currentText()})
            location = ("Cell color: minimum physical det(F) over four integration points; not a mesh-quality certificate."
                        if key == "minimum_ip_det_F" else "Nodal displacement interpolated for display.")
        self.notice.setText(
            f"Increment {self.increment} | load factor {self.data['load_factor']:.7g} (pseudo-time) | "
            f"display deformation ×{self.scale.value():.7g}. {location} Colors rescale for each increment."
        )
        if camera is None:
            self.fit()
        else:
            self.plotter.camera_position = camera
        self._drawn = True
        self.show_probe()

    def show_probe(self, *_):
        if self._closed:
            return
        e, q = self.element.value(), self.gauss.value() - 1
        d = self.data
        vector = lambda values: ", ".join(f"{v:.9g}" for v in values)
        self.probe.setPlainText(
            f"Increment {self.increment}; element {e}; Gauss point {q + 1}; global XYZ axes\n"
            f"Reference position [m]: {vector(d['ip_reference_m'][e, q])} | "
            f"Physical displacement [m]: {vector(d['ip_displacement_m'][e, q])}\n"
            f"Cauchy stress [Pa] (xx, yy, zz, xy, yz, zx): {vector(d['ip_stress_pa'][e, q])}\n"
            f"von Mises [Pa]: {d['ip_von_mises_pa'][e, q]:.9g} | "
            f"Equivalent plastic strain: {d['ip_equivalent_plastic_strain'][e, q]:.9g} | "
            f"Physical det(F): {d['ip_deformation_jacobian'][e, q]:.9g}"
        )
        self.plotter.add_points(np.array([d["ip_display_m"][e, q]]), color="white",
                                 point_size=17, render_points_as_spheres=False, name="probe",
                                 show_scalar_bar=False)
        self.plotter.render()

    def closeEvent(self, event):
        if not self._closed:
            self._closed = True
            self.plotter.close()
        super().closeEvent(event)
