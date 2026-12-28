"""Optional Qt/VTK body colors, displacement, IP stress and bonded-node markers."""

import numpy as np
from PySide6 import QtWidgets as Q
from pyvistaqt import QtInteractor
from .assembly_scene import scene_meshes
from .temperature_display import temperature_plot_options


class AssemblySpatialPanel(Q.QWidget):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review, self._drawn, self._closed = review, False, False
        layout = Q.QVBoxLayout(self)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        self.field = Q.QComboBox()
        for label, key in [("Body identity", "body_index"), ("Displacement magnitude [m]", "displacement_magnitude_m"),
                           ("Unaveraged IP von Mises [Pa]", "ip_von_mises_pa")]:
            self.field.addItem(label, key)
        if getattr(review, "has_temperature_field", False):
            self.field.addItem("Transferred temperature [K]", "temperature_k")
        controls.addWidget(self.field)
        controls.addWidget(Q.QLabel("Deformation scale (display only)"))
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 1e6)
        self.scale.setDecimals(3)
        self.scale.setValue(1)
        controls.addWidget(self.scale)
        self.bond = Q.QComboBox()
        self.bond.addItem("Hide bonded nodes", None)
        for i, row in enumerate(review.bonds):
            self.bond.addItem(row["name"] + " shared nodes", i)
        controls.addWidget(self.bond)
        fit = Q.QPushButton("Fit / iso")
        controls.addWidget(fit)
        self.notice = Q.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        layout.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#10212c")
        probe_controls = Q.QHBoxLayout()
        layout.addLayout(probe_controls)
        probe_controls.addWidget(Q.QLabel("Probe element (zero-based)"))
        self.element = Q.QSpinBox()
        self.element.setRange(0, review.element_count-1)
        probe_controls.addWidget(self.element)
        probe_controls.addWidget(Q.QLabel("Gauss point (one-based)"))
        self.gauss = Q.QSpinBox()
        self.gauss.setRange(1, 4)
        probe_controls.addWidget(self.gauss)
        self.probe = Q.QPlainTextEdit()
        self.probe.setReadOnly(True)
        self.probe.setMaximumHeight(130)
        layout.addWidget(self.probe)
        self.field.currentIndexChanged.connect(self.redraw)
        self.scale.valueChanged.connect(self.redraw)
        self.bond.currentIndexChanged.connect(self.redraw)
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

    def redraw(self, *_):
        if self._closed:
            return
        self.data = self.review.spatial_data(self.scale.value())
        grid, samples = scene_meshes(self.data)
        camera = self.plotter.camera_position if self._drawn else None
        self.plotter.clear()
        self.plotter.add_axes()
        key = self.field.currentData()
        if key == "ip_von_mises_pa":
            self.plotter.add_mesh(grid, style="wireframe", color="#90a7b5", opacity=.15, name="geometry")
            self.plotter.add_mesh(samples, scalars=key, cmap="turbo", point_size=9,
                render_points_as_spheres=True, name="field", scalar_bar_args={"title": "Unaveraged IP von Mises [Pa]", "color": "white"})
            notice = "Four stress samples per element; material boundaries are not smoothed."
        elif key == "body_index":
            count = len(self.data["body_names"])
            self.plotter.add_mesh(grid, scalars=key, preference="cell", show_edges=True, cmap="tab10",
                clim=(-.5, count-.5), n_colors=count, name="field",
                annotations={i: name for i, name in enumerate(self.data["body_names"])},
                scalar_bar_args={"title": "Body", "n_labels": 0, "color": "white"})
            notice = "Body colors follow element ownership. " + "; ".join(
                f"{name}: {material}" for name, material in zip(self.data["body_names"], self.data["material_names"]))
        elif key == "temperature_k":
            options, notice = temperature_plot_options(self.data[key], "Transferred temperature [K]")
            self.plotter.add_mesh(grid, **options)
            notice += " Scale changes geometry only."
        else:
            label = "Displacement magnitude [m]"
            self.plotter.add_mesh(grid, scalars=key, preference="point", show_edges=True, cmap="turbo", name="field",
                scalar_bar_args={"title": label, "color": "white"})
            notice = label + "; scale changes geometry only."
        bond = self.bond.currentData()
        if bond is not None:
            self.plotter.add_points(self.data["node_display_m"][self.data["bond_nodes"][bond]],
                color="#ffad42", point_size=12, render_points_as_spheres=True, name="bond", show_scalar_bar=False)
        self.notice.setText(f"Display deformation ×{self.scale.value():.7g}. {notice}")
        if camera is None:
            self.fit()
        else:
            self.plotter.camera_position = camera
        self._drawn = True
        self.show_probe()

    def show_probe(self, *_):
        if self._closed:
            return
        e, q = self.element.value(), self.gauss.value()-1
        d, body = self.data, self.data["body_index"][e]
        vector = lambda values: ", ".join(f"{value:.9g}" for value in values)
        self.probe.setPlainText(
            f"{d['body_names'][body]} | {d['material_names'][body]} | element {e}, Gauss point {q+1}\n"
            f"Reference position XYZ [m]: {vector(d['ip_reference_m'][e, q])}\n"
            f"Physical displacement XYZ [m]: {vector(d['ip_displacement_m'][e, q])}\n"
            f"Stress [Pa] (xx, yy, zz, xy, yz, zx): {vector(d['ip_stress_pa'][e, q])}\n"
            f"Unaveraged von Mises [Pa]: {d['ip_von_mises_pa'][e, q]:.9g}")
        if "ip_temperature_k" in d:
            self.probe.appendPlainText(
                f"Transferred temperature [K]: {d['ip_temperature_k'][e, q]:.9g}\n"
                f"Thermal strain (engineering): {vector(d['ip_thermal_strain_engineering'][e, q])}\n"
                f"Elastic strain (engineering): {vector(d['ip_elastic_strain_engineering'][e, q])}")
        self.plotter.add_points(np.array([d["ip_display_m"][e, q]]), color="white", point_size=17,
            render_points_as_spheres=False, name="probe", show_scalar_bar=False)
        self.plotter.render()

    def closeEvent(self, event):
        if not self._closed:
            self._closed = True
            self.plotter.close()
        super().closeEvent(event)
