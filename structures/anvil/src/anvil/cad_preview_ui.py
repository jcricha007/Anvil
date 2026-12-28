"""Display-only CAD layer for the Qt workbench. No FE topology lives here."""
import json
from pathlib import Path
from queue import Empty, SimpleQueue
from weakref import proxy

import numpy as np
import pyvista as pv
from PySide6 import QtCore, QtWidgets as Q


class CadView:
    def __init__(self, window, form):
        self.window = proxy(window)  # The window owns this controller and the native viewport.
        self.surfaces = {}
        self.actors = {}
        self.lines = {}
        self.source = Q.QLabel()
        self.source.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.source.setStyleSheet("color: #82d4d0; font-weight: 600")
        self.source.setSizePolicy(Q.QSizePolicy.Ignored, Q.QSizePolicy.Preferred)
        self.source.hide()
        self.style = Q.QComboBox()
        self.style.setAccessibleName("Viewport geometry")
        self.style.addItems(["Shaded", "Shaded with edges", "Wireframe", "Structural mesh"])
        self.style.currentIndexChanged.connect(self.change_style)
        self.style.hide()
        self.bodies = Q.QListWidget()
        self.bodies.setAccessibleName("CAD body visibility and selection")
        self.bodies.setMaximumHeight(165)
        self.bodies.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.bodies.setTextElideMode(QtCore.Qt.ElideRight)
        self.bodies.setStyleSheet("QListWidget::indicator {width: 13px; height: 13px; border: 1px solid #777;}"
                                  "QListWidget::indicator:checked {background-color: #82d4d0; border: 1px solid #82d4d0;}")
        self.bodies.setMinimumHeight(64)
        self.bodies.setToolTip("Check to show a body. Click its name to select it for meshing.")
        self.bodies.itemChanged.connect(self.visibility_changed)
        self.bodies.itemClicked.connect(self.choose)
        form.addRow(self.bodies)
        self.bodies.hide()
        window.controls.extend([self.bodies, self.style])
        self.timer = QtCore.QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.inspect_pending)

    @property
    def active(self):
        return bool(self.surfaces) and self.style.currentText() != "Structural mesh"

    def clear(self):
        self.timer.stop()
        if self.active:
            self.window.plotter.clear()
        self.surfaces.clear()
        self.lines.clear()
        self.actors.clear()
        self.style.hide()
        self.source.hide()
        self.bodies.clear()
        self.bodies.hide()

    def schedule(self):
        # Restore and live HELIX delivery can replace each other within one event turn.
        self.clear()
        self.window.plotter.clear_plane_widgets()
        self.window.plotter.clear()
        self.window.caption.setText("Preparing CAD preview…")
        self.timer.start(0)

    def inspect_pending(self):
        w = self.window
        # Automatic analysis updates start their own mesher after delivery.
        bridge = getattr(w, "_skyfall_design_bridge", None)
        if getattr(bridge, "pipeline", None) is not None:
            w.caption.setText("Updating structural model…")
            return
        if not w.busy and not w._closing:
            w.inspect_cad(automatic=True)

    def install(self, info):
        self.clear()
        w = self.window
        w.plotter.clear_plane_widgets()
        w.plotter.clear()
        triangles = info.get("display_triangles")
        if not triangles:
            for body in info["bodies"][:128]:
                a, b, c, d, e, f = body["bounds_m"]
                w.plotter.add_mesh(pv.Box(bounds=(a, d, b, e, c, f)),
                                   style="wireframe", color="#82d4d0", pickable=False)
            if info["bodies"]:
                w.camera("iso")
            w.caption.setText("CAD preview unavailable. Showing bounds only. "
                              + info.get("preview_error", "No surfaces returned."))
            return
        with QtCore.QSignalBlocker(self.bodies):
            for index, (points, faces, edges) in triangles.items():
                surface = pv.PolyData.from_regular_faces(points, faces)
                outline = None
                if len(edges):
                    outline = pv.PolyData(points, lines=np.column_stack(
                        (np.full(len(edges), 2), edges)).ravel())
                self.surfaces[index] = surface, outline
                name = "Open surfaces  ·  preview only"
                if index >= 0:
                    body = info["bodies"][index]
                    title = body.get("component", f"Body {index + 1}")
                    name = f"{title}  ·  {body['faces']} faces  ·  {body['volume_m3']:.4g} m³"
                item = Q.QListWidgetItem(name, self.bodies)
                item.setData(QtCore.Qt.ItemDataRole.UserRole, index)
                item.setCheckState(QtCore.Qt.CheckState.Checked)
                item.setToolTip(body["name"] if index >= 0 else name)
        self.source.setText(f"{Path(w.value('step')).name}    ·    {info['surface_count']} surfaces")
        self.source.setToolTip(w.value("step"))
        self.bodies.show()
        self.style.show()
        with QtCore.QSignalBlocker(self.style):
            self.style.setCurrentIndex(0)
        self.style.model().item(3).setEnabled(self.matches(w.mesh))
        self.draw(fit=True)

    def matches(self, mesh):
        w = self.window
        if mesh is None or not self.surfaces:
            return False
        meta = mesh.provenance
        return (meta.get("cad_sha256") == w.cad_sha
                and meta.get("selected_body_index") == w.inputs["body"].currentIndex() - 1
                and meta.get("cad_inspection", {}).get("healing", {}).get("heal") == w.heal_cad.isChecked()
                and meta.get("cad_inspection", {}).get("requested_units") == w.value("units"))

    def show_mesh(self, mesh):
        if not self.matches(mesh):
            self.clear()
            return
        self.source.hide()
        self.style.model().item(3).setEnabled(True)
        with QtCore.QSignalBlocker(self.style):
            self.style.setCurrentIndex(3)
        self.actors.clear()
        self.lines.clear()

    def change_style(self):
        if self.active:
            self.draw(fit=not self.actors)
        else:
            self.actors.clear()
            self.lines.clear()
            self.source.hide()
            self.window.redraw(reset_camera=True)

    def draw(self, *, fit):
        w = self.window
        w.plotter.clear_plane_widgets()
        w.plotter.clear()
        self.actors.clear()
        self.lines.clear()
        self.source.show()
        if not w.plotter.renderer.lights:
            w.plotter.enable_lightkit()
        mode = self.style.currentText()
        for index, (poly, outline) in self.surfaces.items():
            wire = mode == "Wireframe"
            self.actors[index] = w.plotter.add_mesh(
                outline if wire and outline is not None else poly,
                name=f"cad-{index}", render=False, reset_camera=False,
                style="wireframe" if wire else "surface", smooth_shading=not wire,
                ambient=0.2, diffuse=0.8, specular=0.18, specular_power=24,
                lighting=not wire, pickable=index >= 0, color="#9ab9c9",
            )
            if mode == "Shaded with edges" and outline is not None:
                self.lines[index] = w.plotter.add_mesh(
                    outline, name=f"outline-{index}", render=False, reset_camera=False,
                    pickable=False, lighting=False, color="#183947")
        self.update_bodies()
        if fit:
            w.camera("iso")

    def update_bodies(self):
        if not self.active:
            return
        w = self.window
        selected = w.inputs["body"].currentIndex() - 1
        self.style.model().item(3).setEnabled(self.matches(w.mesh))
        visible = 0
        for row in range(self.bodies.count()):
            item = self.bodies.item(row)
            index = item.data(QtCore.Qt.ItemDataRole.UserRole)
            actor = self.actors[index]
            actor.visibility = item.checkState() == QtCore.Qt.CheckState.Checked
            if index in self.lines:
                self.lines[index].visibility = actor.visibility
            visible += int(actor.visibility)
            chosen = index >= 0 and index == selected
            actor.prop.color = "#82d4d0" if chosen else "#9ab9c9"
            item.setSelected(chosen)
        detail = (f"Body {selected + 1} selected for meshing." if selected >= 0 else
                  "Click a solid to select it." if w.inputs["body"].count() > 1 else
                  "No closed solids. Review the CAD before meshing.")
        if not visible:
            detail = "All bodies hidden. Check a body in Geometry to show it."
        w.caption.setText(f"CAD preview  ·  {visible}/{len(self.actors)} visible  ·  {detail}")
        w.plotter.render()

    def visibility_changed(self, item):
        if not self.active:
            self.style.setCurrentIndex(0)
        else:
            self.update_bodies()

    def choose(self, item):
        index = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if index >= 0 and item.checkState() == QtCore.Qt.CheckState.Checked:
            self.window.inputs["body"].setCurrentIndex(index + 1)

    def pick(self, picker):
        if not self.window.busy:
            for index, actor in self.actors.items():
                if index >= 0 and actor.visibility and actor == picker.GetActor():
                    self.window.inputs["body"].setCurrentIndex(index + 1)
                    return


class GeometryProgress(Q.QProgressBar):
    """Report native milestones, not a time-based completion estimate."""
    LABELS = {
        "importing_cad": "Reading CAD",
        "tessellating_cad": "Drawing surfaces",
        "generating_linear_mesh": "Generating tetrahedra",
        "generating_quadratic_mesh": "Adding midside nodes",
        "validating_mesh": "Checking mesh",
        "completed": "Loading mesh",
    }

    def __init__(self):
        super().__init__()
        self.setFixedWidth(210)
        self.setAccessibleName("Geometry job progress")
        self.hide()

    def begin(self, action, cad):
        self.paths = SimpleQueue()
        self.path = None
        self.stages = ["importing_cad"] if cad else []
        self.stages.extend(["tessellating_cad"] if action == "cad-inspect" else
                           ["generating_linear_mesh", "generating_quadratic_mesh",
                            "validating_mesh", "completed"])
        self.setRange(0, len(self.stages) + 1)
        self.setValue(0)
        self.setFormat("Starting…")
        self.show()
        return self.paths.put

    def refresh(self):
        if self.path is None:
            try:
                self.path = self.paths.get_nowait()
            except Empty:
                return
        try:
            with self.path.open("rb") as stream:
                stage = json.loads(stream.read(4096))["stage"]
        except (OSError, ValueError, KeyError, TypeError):
            return  # The worker may still be writing or have closed its short workspace.
        if stage in self.stages:
            self.setValue(self.stages.index(stage) + 1)
            self.setFormat(self.LABELS[stage])
