"""Inspect and solve the complete path without editing the active solid study."""
from copy import deepcopy
from pathlib import Path
import os
import queue
import threading

import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .airframe_load_path import read_path
from .airframe_path_setup import study
from .background import start_background
from .solid_viewer import solid_grid


def format_vector(row):
    return ", ".join(f"{v:.6g}" if abs(v) > 1e-12 else "0" for v in row)


def path_worker(messages, cancel, directory, *args):
    def checkpoint():
        if cancel.is_set():
            raise InterruptedError("Canceled.")
    try:
        checkpoint()
        result = (read_path(directory, checkpoint=checkpoint) if directory else study(*args, cancel))
        checkpoint()
        messages.put((result, None))
    except Exception as exc:
        messages.put((None, exc))


class LoadPathDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | Structural load path")
        self.resize(1270, 840)
        self.busy = self.closing = self.closed = False
        self.value = self.pin = self.linked = None
        self.messages = queue.Queue()
        self.cancel = threading.Event()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.fields, self.lines = {}, {}
        self.links = deepcopy(getattr(parent, "component_links", {}))
        self.datums = [None]
        page = Q.QVBoxLayout(self)
        split = Q.QSplitter()
        page.addWidget(split, 1)
        self.setup = Q.QWidget()
        form = self.form = Q.QFormLayout(self.setup)
        form.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        scroll = Q.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.setup)
        scroll.setMinimumWidth(385)
        split.addWidget(scroll)
        right = Q.QWidget()
        view = Q.QVBoxLayout(right)
        split.addWidget(right)
        split.setSizes([420, 835])

        def section(title):
            label = Q.QLabel(title)
            label.setStyleSheet("font-weight:600; color:#ffac5b; padding-top:5px")
            form.addRow(label)

        def field(key, label, default="", choose=None):
            box = self.fields[key] = Q.QLineEdit(default)
            box.textChanged.connect(self.invalidate)
            if choose:
                line = self.lines[key] = Q.QHBoxLayout()
                line.addWidget(box)
                browse = Q.QPushButton("Browse")
                browse.clicked.connect(lambda: self.choose(key, choose))
                line.addWidget(browse)
                form.addRow(label, line)
            else:
                form.addRow(label, box)
            return box

        def note(text):
            label = Q.QLabel(text)
            label.setWordWrap(True)
            form.addRow(label)
            return label

        section("1   Structure")
        self.mode = Q.QComboBox()
        self.mode.addItems(["Tapered wing panel", "Prepared bonded assembly", "HELIX wing case"])
        form.addRow("Model", self.mode)
        self.helix_file = self.helix_packet = None
        self.open_helix = Q.QPushButton("Open HELIX STEP…")
        self.open_helix.clicked.connect(self.load_helix)
        self.current_helix = Q.QPushButton("Use inspected STEP")
        self.current_helix.clicked.connect(lambda: self.load_helix(current=True))
        self.helix_cases = Q.QComboBox()
        self.helix_cases.currentIndexChanged.connect(self.describe_helix)
        form.addRow(self.open_helix, self.current_helix)
        form.addRow("Wing load case", self.helix_cases)
        self.helix_note = note("Open a STEP exported with a HELIX connection plan.")
        self.panel_note = note("Two solid skins join a central web. Only the internal root fitting is restrained. "
                               "A HELIX axis locates the idealized web. Section sizes are independent inputs.")
        self.datum = Q.QComboBox()
        self.datum.addItem("Manual endpoints")
        info = getattr(parent, "_path_datum", None)
        if (info and parent.cad_binding and parent.cad_sha == info["sha256"]
                and parent.cad_source()[:3] == parent.cad_binding):
            for channel in info["channels"]:
                if channel["stock"]:
                    self.datums.append(dict(file=info["file"], sha256=info["sha256"], channel=channel))
                    self.datum.addItem("HELIX / " + channel["key"])
        form.addRow("Spar axis", self.datum)
        self.reverse = Q.QCheckBox("Reverse root and tip")
        form.addRow(self.reverse)
        for key, label, default in (
                ("root", "Root XYZ [m]", "0, 0, 0"), ("tip", "Tip XYZ [m]", "0, .4, 0"),
                ("up", "Up direction", "0, 0, 1"), ("chord", "Root chord [mm]", "160"),
                ("tip_chord", "Tip chord [mm]", "120"), ("clear_height", "Clear web height [mm]", "40"),
                ("skin", "Skin thickness [mm]", "3"), ("web", "Web thickness [mm]", "8"),
                ("fitting_length", "Fitting length [mm]", "25"), ("spans", "Span divisions", "8"),
                ("half_chord_cells", "Divisions per side", "2"), ("thickness_cells", "Through each skin", "1"),
                ("density", "Default density [kg/m³]", "2700")):
            field(key, label, default)
        self.panel_keys = list(self.fields)
        field("assembly", "Unloaded case", choose="json")
        field("spars", "Spar names", "main_spar")
        field("mounts", "Mount names", "root_fitting")
        self.prepared_note = note("Use a conforming C3D10 assembly with declared bonds and restrained mounts. "
                                  "Separate multiple body names with commas. Accelerations require density pins for all bodies.")
        self.foundry = Q.QCheckBox("Use named FOUNDRY cards")
        self.foundry.setEnabled(bool(self.links))
        form.addRow(self.foundry)
        if self.links:
            note("Available components · " + ", ".join(sorted(self.links)))
        self.material_note = note("Panel defaults · isotropic 70 GPa, ν 0.30. Check component assignments before solving.")

        self.first_load_row = form.rowCount()
        section("2   Aerodynamic skin load")
        field("region", "Skin face region", "upper_wall").setToolTip("Panel regions are upper_wall and lower_wall")
        self.kind = Q.QComboBox()
        self.kind.addItems(["Uniform pressure", "WHISPER pressure"])
        form.addRow("Source", self.kind)
        field("pressure", "Inward pressure [Pa]", "500")
        field("source", "Evidence", choose="folder")
        self.current = Q.QPushButton("Use current WHISPER result")
        form.addRow(self.current)
        self.current.clicked.connect(self.use_current)
        self.current.setEnabled(bool(getattr(parent, "_skyfall_design_bridge", None)))
        field("marker", "Wall marker", "aircraft")
        field("reference", "Opposing pressure [Pa]", "101325")
        field("distance", "Max projection [mm]", "0.5")
        self.cfd_note = note("Select a matching wall. A pressure bundle preserves its original marker and opposing pressure.")
        self.dual = Q.QCheckBox("Load a second skin")
        form.addRow(self.dual)
        field("second_region", "Second face region", "lower_wall")
        field("second_pressure", "Inward pressure [Pa]", "250")
        field("second_source", "Second evidence", choose="folder").setPlaceholderText("Same raw run if blank")
        field("second_marker", "Second marker", "lower")
        section("3   Additional loads in global axes")
        field("gravity", "Gravity [m/s²]", "0, 0, 0")
        field("frame", "Frame acceleration [m/s²]", "0, 0, 0")
        field("node", "Point node (from 0)")
        field("point", "Point XYZ [N]", "0, 0, 0")
        self.after_load_row = form.rowCount()
        section("4   Native solve")
        field("solver", "CalculiX", parent.value("executable") or os.getenv("ANVIL_CALCULIX_EXECUTABLE", ""), "exe")
        field("output", "Studies", str(Path("runs").resolve()), "folder")
        self.fields["source"].textChanged.connect(self.unlink)
        self.dual.toggled.connect(self.change)
        self.mode.currentIndexChanged.connect(self.change)
        self.kind.currentIndexChanged.connect(self.change)
        self.datum.currentIndexChanged.connect(self.change)
        self.reverse.toggled.connect(self.change)
        self.foundry.toggled.connect(self.invalidate)

        self.banner = Q.QLabel("Preview a restrained component path before solving.")
        self.banner.setWordWrap(True)
        view.addWidget(self.banner)
        self.plotter = QtInteractor(right, auto_update=False, multi_samples=0)
        self.plotter.set_background("#121519")
        view.addWidget(self.plotter.interactor, 4)
        row = Q.QHBoxLayout()
        self.transparent = Q.QCheckBox("Transparent skins")
        self.transparent.setChecked(True)
        self.transparent.toggled.connect(self.draw)
        row.addWidget(self.transparent)
        self.arrows = Q.QCheckBox("Force directions")
        self.arrows.setChecked(True)
        self.arrows.setToolTip("One red arrow for each nonzero wall resultant. Direction only, at the wall center.")
        self.arrows.toggled.connect(self.draw)
        row.addWidget(self.arrows)
        row.addWidget(Q.QLabel("Blue skin   ·   Gold spar   ·   Green mount   ·   White restraints"))
        row.addStretch()
        view.addLayout(row)
        self.details = Q.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(140)
        view.addWidget(self.details, 1)
        self.status = Q.QLabel()
        self.status.setWordWrap(True)
        page.addWidget(self.status)
        row = Q.QHBoxLayout()
        page.addLayout(row)
        for key, title, slot in (("preview", "Preview load path", self.preview),
                                 ("solve", "Run CalculiX", self.solve),
                                 ("reopen", "Reopen study", self.reopen),
                                 ("review", "Bonds and stresses", self.review),
                                 ("stop", "Cancel", lambda: self.cancel.set()),
                                 ("dismiss", "Close", self.reject)):
            button = Q.QPushButton(title)
            button.clicked.connect(slot)
            button.setAutoDefault(False)
            row.addWidget(button)
            setattr(self, key+"_button", button)
        self.change()

    def unlink(self):
        self.linked = None

    def choose(self, key, kind):
        if kind == "folder":
            value = Q.QFileDialog.getExistingDirectory(self, "Choose folder")
        else:
            value = Q.QFileDialog.getOpenFileName(self, "Choose file", "", "*."+kind)[0]
        if value:
            self.fields[key].setText(value)
            if key == "source":
                self.unlink()
                if (Path(value)/"whisper-evidence.json").is_file():
                    self.fields["marker"].setText("modelSurface")

    def use_current(self):
        try:
            source = self.parent()._skyfall_design_bridge._pressure_candidate()
            self.fields["source"].setText(source["evidence"])
            self.linked = deepcopy(source)
            self.invalidate()
            self.status.setText("Linked WHISPER run " + source["id"][:12])
        except Exception as exc:
            self.status.setText(str(exc))

    def load_helix(self, *_args, current=False):
        from .helix_connections import inspect
        owner = self.parent()
        if current:
            info = getattr(owner, "_path_datum", None)
            if not info or info["sha256"] != owner.cad_sha or owner.cad_source()[:3] != owner.cad_binding:
                self.status.setText("Inspect the current structural STEP first.")
                return
            path = info["file"]
        else:
            path, _ = Q.QFileDialog.getOpenFileName(self, "Open HELIX connection plan", "", "STEP (*.step *.stp)")
            if not path:
                return
        self.invalidate()
        self.helix_file = self.helix_packet = None
        self.helix_cases.clear()
        self.helix_note.setText("Select a HELIX STEP with wing cases.")
        try:
            pin, data = inspect(path)
            if current and pin != info["sha256"]:
                raise ValueError("The inspected STEP changed. Inspect it again.")
            self.helix_file, self.helix_packet = (path, pin), data
            self.helix_cases.addItems([s.case.name for s in data.studies])
        except Exception as exc:
            self.status.setText(str(exc)[:500])

    def describe_helix(self, index):
        self.invalidate()
        if self.helix_packet is None or index < 0:
            return
        case = self.helix_packet.studies[index].case
        self.helix_note.setText(
            f"{Path(self.helix_file[0]).name} · {self.helix_file[1][:12]}\n"
            f"{case.wing} · rib {case.rib} · upper {case.upper_pa:g} Pa · lower {case.lower_pa:g} Pa\n"
            f"Gravity {case.gravity} · frame {case.acceleration} m/s²\n"
            "Reduced panel with two skins, web, one rib station and a restrained root fitting. "
            "Ideal bonds only. Fastener stresses and adhesive compliance are excluded.")

    def change(self, *_):
        helix = self.mode.currentIndex() == 2
        panel, cfd = not self.mode.currentIndex(), bool(self.kind.currentIndex())
        for widget in (self.open_helix, self.helix_cases, self.helix_note):
            self.form.setRowVisible(widget, helix)
        for row in range(self.first_load_row, self.after_load_row):
            self.form.setRowVisible(row, not helix)
        datum = self.datums[self.datum.currentIndex()]
        for key in self.panel_keys:
            self.form.setRowVisible(self.lines.get(key, self.fields[key]), panel)
        for box in (self.panel_note, self.datum, self.material_note):
            self.form.setRowVisible(box, panel)
        self.form.setRowVisible(self.reverse, panel and bool(datum))
        for key in ("root", "tip"):
            self.fields[key].setReadOnly(bool(datum))
        if datum:
            ends = [datum["channel"][k] for k in ("start_m", "end_m")]
            if self.reverse.isChecked():
                ends.reverse()
            for key, xyz in zip(("root", "tip"), ends):
                self.fields[key].setText(", ".join(f"{x:.6g}" for x in xyz))
                self.fields[key].setToolTip(", ".join(str(x) for x in xyz))
                self.fields[key].setCursorPosition(0)
        for key in ("assembly", "spars", "mounts"):
            self.form.setRowVisible(self.lines.get(key, self.fields[key]), not panel and not helix)
        self.form.setRowVisible(self.prepared_note, not panel and not helix)
        if helix:
            self.invalidate()
            return
        for key in ("source", "marker", "reference", "distance"):
            self.form.setRowVisible(self.lines.get(key, self.fields[key]), cfd)
        for box in (self.current, self.cfd_note):
            self.form.setRowVisible(box, cfd)
        self.form.setRowVisible(self.fields["pressure"], not cfd)
        dual = self.dual.isChecked()
        self.form.setRowVisible(self.fields["second_region"], dual)
        self.form.setRowVisible(self.fields["second_pressure"], dual and not cfd)
        self.form.setRowVisible(self.lines["second_source"], dual and cfd)
        self.form.setRowVisible(self.fields["second_marker"], dual and cfd)
        self.invalidate()

    def invalidate(self, *_):
        self.value = self.pin = None
        self.plotter.clear()
        self.details.clear()
        self.banner.setText("Preview the current geometry, joints and loads.")
        self.status.clear()
        self.controls()

    def controls(self):
        for item in (self.setup, self.preview_button, self.reopen_button):
            item.setEnabled(not self.busy)
        self.stop_button.setEnabled(self.busy)
        self.solve_button.setEnabled(not self.busy and self.pin is not None)
        self.review_button.setEnabled(not self.busy and bool(self.value and "native" in self.value))

    def preview(self):
        self.start()

    def solve(self):
        if self.pin:
            self.start(pin=self.pin)

    def reopen(self):
        directory = Q.QFileDialog.getExistingDirectory(self, "Open airframe-path folder")
        if directory:
            self.start(directory=directory)

    def start(self, *, directory=None, pin=None):
        if self.busy:
            return
        fields = {key: field.text().strip() for key, field in self.fields.items()}
        helix = self.mode.currentIndex() == 2
        if helix and not directory:
            if not self.helix_file or self.helix_cases.currentIndex() < 0:
                self.status.setText("Choose a HELIX structural STEP and load case.")
                return
            fields["helix_case"] = (*self.helix_file, self.helix_cases.currentIndex())
        if not self.mode.currentIndex() or helix:
            fields["assembly"] = ""
        elif not fields["assembly"] and not directory:
            self.status.setText("Select the unloaded bonded assembly.")
            return
        fields.update(foundry=self.foundry.isChecked(), reverse=self.reverse.isChecked(), dual=self.dual.isChecked(),
                      whisper=not helix and bool(self.kind.currentIndex()))
        try:
            if not directory and fields["whisper"] and self.linked:
                if self.parent()._skyfall_design_bridge._pressure_candidate() != self.linked:
                    raise ValueError("Linked WHISPER run changed. Select the current result again.")
            if not directory and fields["foundry"] and self.parent().component_links != self.links:
                raise ValueError("FOUNDRY cards changed. Reopen the dialog.")
        except Exception as exc:
            self.invalidate()
            self.status.setText(str(exc))
            return
        self.reviewing = bool(directory)
        self.busy = True
        self.invalidate()
        self.status.setText("Checking assembly and loads..." if not pin else "Verifying inputs and solving...")
        self.cancel = threading.Event()
        self.timer.start(120)
        args = (self.messages, self.cancel, directory, fields, self.links,
                self.datums[self.datum.currentIndex()], pin)
        start_background(lambda: path_worker(*args))

    def poll(self):
        try:
            result, error = self.messages.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self.busy = False
        if self.closing:
            self.reject()
            return
        try:
            if self.cancel.is_set():
                raise InterruptedError("Canceled. Reopen a completed study explicitly.")
            if error:
                raise error
            self.value = result
            case, audit = result["case"], result["audit"]
            loaded = "native" in result
            if not loaded:
                self.pin = audit["case_sha256"]
            self.draw()
            route = audit["route"]
            self.banner.setText("   →   ".join(", ".join(route[k]) for k in ("skins", "spars", "mounts")))
            lines = [f"{region} [N]    {format_vector(force)}" for region, force in audit["wall_forces_n"].items()]
            lines.extend([
                f"Total force [N]    {format_vector(audit['applied_force_n'])}",
                f"Total moment [N m]    {format_vector(audit['applied_moment_nm'])}    "
                f"about [{format_vector(audit['moment_origin_m'])}] m"])
            if "helix" in case.mesh.provenance:
                origin = case.mesh.provenance["helix"]
                lines.append(f"HELIX · {case.name} · STEP {origin['step_sha256'][:12]} · ideal bonds")
                lines.append("Sources    " + " / ".join(origin["sources"].values()))
                if origin["foundry_overrides"]:
                    lines.append("FOUNDRY overrides    " + ", ".join(origin["foundry_overrides"]))
            if loaded:
                native = result["native"]["result"]
                for b in native["bonds"]:
                    lines.append(f"{b['body_a']} → {b['body_b']} [N]    {format_vector(b['force_on_b_n'])}")
                reactions = np.sum([b["support_reaction_n"] for b in native["bodies"]], axis=0)
                lines.append("Mount reaction [N]    " + format_vector(reactions))
                arm = np.asarray(case.mesh.nodes) - audit["moment_origin_m"]
                moment = np.cross(arm, native["reaction_n"]).sum(axis=0)
                lines.append("Reaction moment [N m]    " + format_vector(moment))
                lines.append(f"Largest relative residual    {max(native['checks'].values()):.4g}")
            else:
                lines.append("Joints    " + "   ·   ".join(f"{b.body_a} / {b.body_b}" for b in case.bonds))
            for region, transfer in audit["transfer"].items():
                if "pressure_sha256" in transfer:
                    lines.append(f"{region} WHISPER pressure SHA-256    {transfer['pressure_sha256']}")
            for b in case.bodies:
                density = (f"   {case.body_acceleration.density_kg_m3[b.name]:g} kg/m³"
                           if case.body_acceleration else "")
                lines.append(f"{b.name}    {b.material.name}   {b.material.young_modulus_pa/1e9:g} GPa{density}")
            self.details.setPlainText("\n".join(lines))
            if loaded:
                self.status.setToolTip(str(result["directory"]))
            prefix = "Review only, setup unchanged" if self.reviewing else "Verified saved study"
            self.status.setText((prefix + " \u00b7 " + result["directory"].name) if loaded else
                "Preview only. Check material assignments and mounting conditions before solving.")
        except Exception as exc:
            self.invalidate()
            self.status.setText(str(exc)[:500])
        self.controls()

    def draw(self, *_):
        if not self.value:
            return
        case, audit = self.value["case"], self.value["audit"]
        mesh = solid_grid(case)
        self.plotter.clear()
        role = audit["route"]
        for body in case.bodies:
            skin = body.name in role["skins"] or body.name in ("upper_skin", "lower_skin")
            color = ("#89c4ef" if skin else "#ffa647" if body.name in role["spars"]
                     else "#58c398" if body.name in role["mounts"] else "#adb0bb")
            self.plotter.add_mesh(mesh.extract_cells(body.elements), color=color,
                                  opacity=.28 if skin and self.transparent.isChecked() else 1.,
                                  show_edges=False, pickable=False)
        points = np.asarray(case.mesh.nodes)
        self.plotter.add_points(points[[s.node for s in case.supports]], color="white", point_size=4)
        if self.arrows.isChecked():
            length = .15*float(np.ptp(points, axis=0).max())
            for region, vector in audit["wall_forces_n"].items():
                force = np.asarray(vector)
                magnitude = np.linalg.norm(force)
                if magnitude <= 1e-10:
                    continue
                direction = force/magnitude
                at = points[case.mesh.region_nodes(region)].mean(axis=0)
                self.plotter.add_arrows((at-length*direction)[None, :], direction[None, :].copy(),
                                        mag=length, color="#ff674c", pickable=False)
        self.plotter.add_axes()
        self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.plotter.render()

    def review(self):
        if self.busy or not self.value or "native" not in self.value:
            return
        from .assembly_review import AssemblyReview
        from .assembly_review_ui import AssemblyReviewDialog
        try:
            review = AssemblyReview(self.value["native"]["directory"])
            if review.request_sha256 != self.value["audit"]["case_sha256"]:
                raise ValueError("The saved assembly changed. Reopen the study.")
            AssemblyReviewDialog(review, self).exec()
        except Exception as exc:
            self.status.setText(str(exc))

    def done(self, result):
        if self.closed:
            return
        if self.busy:
            self.closing = True
            self.cancel.set()
            return
        self.closed = True
        self.timer.stop()
        self.plotter.close()
        super().done(result)

    def reject(self):
        self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        self.reject()
        if self.busy:
            event.ignore()
        else:
            event.accept()
