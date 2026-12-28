"""Optional 3D temperature, body identity and recovered integration-point flux."""

import numpy as np
from PySide6 import QtWidgets as Q
from pyvistaqt import QtInteractor
from .thermal_solid_review import scene_meshes
from .temperature_display import temperature_plot_options


class ThermalSolidSpatialPanel(Q.QWidget):
    def __init__(self,review,parent=None):
        super().__init__(parent)
        self.review, self._drawn, self._closed = review,False,False
        self.data = review.spatial_data()
        layout = Q.QVBoxLayout(self)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        self.field = Q.QComboBox()
        for label,key in [("Temperature [K]","temperature_k"),("Body identity","body_index"),
                          ("Recovered IP |q| [W/m²]","ip_heat_flux_magnitude_w_m2")]:
            self.field.addItem(label,key)
        controls.addWidget(self.field)
        self.interface = Q.QComboBox()
        self.interface.addItem("Hide interface nodes",None)
        for i,row in enumerate(review.interfaces):
            self.interface.addItem(row["name"]+" shared nodes",i)
        controls.addWidget(self.interface)
        fit = Q.QPushButton("Fit / iso")
        controls.addWidget(fit)
        self.notice = Q.QLabel("Undeformed geometry. Four recovered flux samples per element; no averaging across bodies.")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.plotter = QtInteractor(self,auto_update=False,multi_samples=0)
        layout.addWidget(self.plotter.interactor,1)
        self.plotter.set_background("#10212c")
        probe_controls = Q.QHBoxLayout()
        layout.addLayout(probe_controls)
        probe_controls.addWidget(Q.QLabel("Probe element (zero-based)"))
        self.element = Q.QSpinBox()
        self.element.setRange(0,review.element_count-1)
        probe_controls.addWidget(self.element)
        probe_controls.addWidget(Q.QLabel("Gauss point (one-based)"))
        self.gauss = Q.QSpinBox()
        self.gauss.setRange(1,4)
        probe_controls.addWidget(self.gauss)
        self.probe = Q.QPlainTextEdit()
        self.probe.setReadOnly(True)
        self.probe.setMaximumHeight(110)
        layout.addWidget(self.probe)
        self.field.currentIndexChanged.connect(self.redraw)
        self.interface.currentIndexChanged.connect(self.redraw)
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

    def redraw(self,*_):
        if self._closed:
            return
        grid,samples = scene_meshes(self.data)
        camera = self.plotter.camera_position if self._drawn else None
        self.plotter.clear()
        self.plotter.add_axes()
        key = self.field.currentData()
        notice = "Undeformed geometry. Four recovered flux samples per element; no averaging across bodies."
        if key == "ip_heat_flux_magnitude_w_m2":
            self.plotter.add_mesh(grid,style="wireframe",color="#90a7b5",opacity=.15,name="geometry")
            self.plotter.add_mesh(samples,scalars=key,cmap="turbo",point_size=9,
                render_points_as_spheres=True,name="field",scalar_bar_args={"title":"Recovered IP |q| [W/m²]","color":"white"})
        elif key == "body_index":
            count = len(self.data["body_names"])
            self.plotter.add_mesh(grid,scalars=key,preference="cell",show_edges=True,cmap="tab10",
                clim=(-.5,count-.5),n_colors=count,name="field",
                annotations={i:n for i,n in enumerate(self.data["body_names"])},scalar_bar_args={"title":"Body","n_labels":0,"color":"white"})
        else:
            options, temperature_notice = temperature_plot_options(self.data[key], "Temperature [K]")
            self.plotter.add_mesh(grid, **options)
            notice = "Undeformed geometry. " + temperature_notice
        self.notice.setText(notice)
        i = self.interface.currentData()
        if i is not None:
            self.plotter.add_points(self.data["nodes"][self.data["interface_nodes"][i]],color="#ffad42",
                point_size=12,render_points_as_spheres=True,name="interface",show_scalar_bar=False)
        if camera is None:
            self.fit()
        else:
            self.plotter.camera_position = camera
        self._drawn = True
        self.show_probe()

    def show_probe(self,*_):
        if self._closed:
            return
        e,q,d = self.element.value(),self.gauss.value()-1,self.data
        body = d["body_index"][e]
        vector = lambda v: ", ".join(f"{x:.9g}" for x in v)
        self.probe.setPlainText(f"{d['body_names'][body]} | k = {d['conductivity_w_mk'][body]:.9g} W/(m K) | element {e}, Gauss point {q+1}\n"
            f"Position XYZ [m]: {vector(d['ip_position_m'][e,q])}\nTemperature [K]: {d['ip_temperature_k'][e,q]:.9g}\n"
            f"Recovered heat flux XYZ [W/m²]: {vector(d['ip_heat_flux_w_m2'][e,q])}")
        self.plotter.add_points(np.array([d["ip_position_m"][e,q]]),color="white",point_size=17,
            name="probe",show_scalar_bar=False)
        self.plotter.render()

    def closeEvent(self,event):
        if not self._closed:
            self._closed = True
            self.plotter.close()
        super().closeEvent(event)
