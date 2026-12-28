"""Loads workspace. Reading a linked source never runs or edits a study."""
from queue import Empty, SimpleQueue

from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .load_study import add_static_loading, source_summary
from .solid_workspace_ui import actions, button, label, section


def inspect_link(queue, token, path):
    try:
        detail = source_summary(path)
    except Exception as exc:
        detail = f"Cannot verify this run · {str(exc)[:240]}"
    queue.put((token, detail))


class LoadWorkspace:
    def __init__(self, w, mesh_form):
        self.w = w
        self.messages = SimpleQueue()
        self.pending = self.token = None
        self.preview = self.mapped = self.origin = None
        self.mesh_info = label("", "readout")
        mesh_form.addRow(self.mesh_info)
        panel = Q.QWidget()
        form = self.form = Q.QFormLayout(panel)
        section(form, "WHISPER results")
        self.info = label("", "readout")
        form.addRow(self.info)
        actions(w, form, ("Refresh", self.refresh), ("Pressure…", w.open_pressure_study))
        self.toggle = Q.QCheckBox("Show pressure on aircraft")
        self.toggle.toggled.connect(lambda *_: w.redraw())
        form.addRow(self.toggle)
        self.toggle.hide()
        self.apply_pressure = button(w, "Use mapped forces", self.transfer)
        form.addRow(self.apply_pressure)
        self.apply_pressure.hide()
        form.addRow(button(w, "Structural load path...", self.open_path))
        form.addRow(button(w, "HELIX installed assembly...", self.open_installed))
        section(form, "Static loads")
        self.kind = Q.QComboBox()
        self.kind.addItems(["Gravity", "Frame acceleration", "Point force"])
        form.addRow("Load type", self.kind)
        self.density = Q.QLineEdit()
        self.density.setPlaceholderText("Required for acceleration")
        form.addRow("Density [kg/m³]", self.density)
        self.node = Q.QLineEdit()
        self.node.setPlaceholderText("Pick on mesh or type index")
        form.addRow("Node (from 0)", self.node)
        self.vectors = {}
        for kind, defaults in (("Gravity", ["0", "0", "-9.80665"]),
                               ("Frame acceleration", ["0"]*3), ("Point force", ["0"]*3)):
            self.vectors[kind] = [Q.QLineEdit(v) for v in defaults]
            for axis, field in zip("XYZ", self.vectors[kind]):
                form.addRow(axis + (" [N]" if kind == "Point force" else " [m/s²]"), field)
        self.note = label("")
        form.addRow(self.note)
        self.add = button(w, "Add load to static case", self.apply, primary=True)
        form.addRow(self.add)
        actions(w, form, ("Clear loads", w.clear_loads),
                ("Setup", lambda: w.show_setup_panel("Material, supports and loads")))
        self.feedback = label("")
        form.addRow(self.feedback)
        w.controls.extend((panel, self.toggle))
        self.kind.currentTextChanged.connect(self.change)
        self.change()
        self.page = w.scroll_panel(panel)
        w.toolbox.addItem(self.page, "Loads and CFD")
        self.status("Select a retained run in Apply pressure.")
        self.timer = QtCore.QTimer(w)
        self.timer.timeout.connect(self.tick)
        self.timer.start(900)

    def open_installed(self):
        from .fitted_ui import InstalledDialog
        from tempfile import TemporaryDirectory
        from .fitted_handoff import inherit
        with TemporaryDirectory(prefix="anvil-helix-") as scratch:
            dialog = InstalledDialog(self.w)
            try:
                incoming = inherit(self.w.value("step"), scratch)
                if incoming:
                    folder, link = incoming
                    dialog.load(folder)
                    dialog.inherited = link
                    dialog.source.setText("Active HELIX assembly / "+dialog.source.text())
            except Exception as exc:
                dialog.status.setText("Cannot load the active HELIX assembly. "+str(exc)[:300])
            dialog.exec()

    def open_path(self):
        from .airframe_path_ui import LoadPathDialog
        LoadPathDialog(self.w).exec()

    def status(self, text):
        self.info.setText(text)
        self.mesh_info.setText(text)
        self.mesh_info.setVisible(bool(getattr(self.w, "_skyfall_design_bridge", None)))

    def refresh(self):
        self.token = self.checked = None
        self.tick()

    def tick(self):
        w = self.w
        bridge = getattr(w, "_skyfall_design_bridge", None)
        if not bridge or w.busy or not (self.page.isVisible() or self.mesh_info.parentWidget().isVisible()):
            return
        # Read the small SKYFALL mailbox only. Mesh/CAD binding is checked again
        # by pressure_source or pressure_mesh_source before any transfer.
        try:
            source = bridge._pressure_candidate()
            token = (source["id"], source["revision"], source["evidence"])
            reason = None
        except (AttributeError, KeyError, OSError, ValueError, TypeError) as exc:
            reason = str(exc)
            token = (None, reason)
        if token != self.token:
            if self.origin and self.origin != token:
                showing = self.toggle.isChecked()
                self.reset()
                if showing:
                    w.redraw()
                self.feedback.setText("The linked run changed. Preview the new pressure field.")
            self.token = token
            self.checked = None
            self.status(reason or f"Run {token[0][:12]} · Checking retained CFD…")
        try:
            finished, summary = self.messages.get_nowait()
        except Empty:
            pass
        else:
            self.pending = None
            if finished == token:
                self.status(f"Run {token[0][:12]}\n{summary}")
                return
            self.checked = None
        if reason or self.pending or getattr(self, "checked", None) == token:
            return
        self.pending = self.checked = token
        messages = self.messages
        start_background(lambda: inspect_link(messages, token, token[2]))

    def change(self):
        kind = self.kind.currentText()
        for name, fields in self.vectors.items():
            for field in fields:
                self.form.setRowVisible(field, name == kind)
        self.form.setRowVisible(self.node, kind == "Point force")
        self.form.setRowVisible(self.density, kind != "Point force")
        self.note.setText({"Gravity": "Applies mass × gravity in aircraft axes. Z is up.",
            "Frame acceleration": "Enter aircraft acceleration. Inertial force acts in the opposite direction.",
            "Point force": "Pick a node on the structural mesh. Local stress near a point force is mesh dependent."}[kind])

    def reset(self, *, mesh=False):
        self.preview = self.mapped = self.origin = None
        self.apply_pressure.hide()
        with QtCore.QSignalBlocker(self.toggle):
            self.toggle.setChecked(False)
        self.toggle.hide()
        self.feedback.clear()
        if mesh:
            self.node.clear()
            self.density.clear()

    def show_preview(self, study, source):
        self.preview = study["packet"]
        self.mapped = study["mapped"]
        self.origin = (source["id"], source["revision"], source["evidence"]) if source else None
        self.apply_pressure.show()
        self.w.show_setup_panel("Loads and CFD")
        self.toggle.show()
        with QtCore.QSignalBlocker(self.toggle):
            self.toggle.setChecked(True)
        self.w.redraw()
        self.feedback.setText("Preview only. Use mapped forces for a combined static case, or Pressure for a linked solve.")

    def transfer(self):
        w = self.w
        if self.mapped is None or w.geometry_dirty or w.busy or w.cad_view.active:
            return
        mapped = self.mapped
        if self.origin:
            try:
                source = w._skyfall_design_bridge.pressure_source()
                if (source["id"], source["revision"], source["evidence"]) != self.origin:
                    raise ValueError("Linked run changed. Preview the new pressure field.")
            except (ValueError, AttributeError, KeyError, OSError, TypeError) as exc:
                self.feedback.setText(str(exc))
                return
        if Q.QMessageBox.question(w, "Use mapped forces",
                "Replace current material, supports and loads with this pressure study? "
                "This freezes the mapped forces on this mesh. A combined static case does not "
                "automatically follow later CFD results.", Q.QMessageBox.Yes | Q.QMessageBox.No,
                Q.QMessageBox.No) != Q.QMessageBox.Yes:
            return
        # Keep the active mesh identity. The study added a synthetic exterior
        # region only for mapping, and contains ordinary nodal forces.
        if mapped is not self.mapped or w.geometry_dirty or w.busy:
            self.feedback.setText("Study changed. Preview the pressure field again.")
            return
        case = mapped.model_copy(update={"mesh": w.mesh})
        # The study can use a different material from a prior component.
        if getattr(w, "_skyfall_static_material", None) != case.material:
            w.applied_component = None
            w._skyfall_static_material = w._skyfall_material_ref = w._skyfall_modal_density = None
            self.density.clear()
        w.inputs["analysis"].setCurrentText("Static")
        w.inputs["E"].setText(str(case.material.young_modulus_pa))
        w.inputs["nu"].setText(str(case.material.poisson_ratio))
        w.fixed(case)
        w.boundaries.setChecked(True)
        self.feedback.setText("Mapped forces applied. Add other loads here, then open Solve.")

    def apply(self):
        w = self.w
        try:
            if w.value("analysis") != "Static" or w.geometry_dirty or w.cad_view.active or not w.case:
                raise ValueError("Choose Static and a current structural mesh with restraints first.")
            if self.preview and self.toggle.isChecked():
                raise ValueError("Hide the pressure preview before editing the static case. Preview loads are separate.")
            kind = self.kind.currentText()
            if kind != "Point force" and not self.density.text().strip():
                raise ValueError("Enter the material density in kg/m³.")
            case, net = add_static_loading(w.active_case(), kind,
                [float(field.text()) for field in self.vectors[kind]],
                node=int(self.node.text()) if kind == "Point force" else None,
                density=float(self.density.text()) if kind != "Point force" else None)
            w.fixed(case)
            w.boundaries.setChecked(True)
            self.feedback.setText(f"{kind} added · XYZ [N] " + ", ".join(f"{x:.6g}" for x in net))
        except (ValueError, TypeError) as exc:
            self.feedback.setText(str(exc))
