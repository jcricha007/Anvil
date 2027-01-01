"""A separate whole-aircraft study. Never edits the active solid case."""
import json
from pathlib import Path
import queue
import threading

import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .background import start_background
from .beam_archives import _bytes
from .fitted_case import Setup, digest, proposed_seats, read_kit, source_cards
from .fitted_equipment_ui import EquipmentPage, report_lines, show_mounts
from .fitted_maneuver import STANDARD_G, acceleration, describe as describe_loads, vertical_frame
from .fitted_quadratic import MAX_NODES
from .fitted_scene import surfaces
from . import fitted_scene_ui as scene
from .fitted_study import _array
from .fitted_strength_ui import StrengthPage
from .fitted_worker import isolated
from .solid_workspace_ui import label


def _work(messages, cancel, request, runtime=None):
    try:
        messages.put((isolated(request, cancel, runtime=runtime), None))
    except Exception as exc:
        messages.put((None, str(exc)))


def _vector(text):
    return tuple(float(z) for z in text.replace(",", " ").split())


def _row(table, values, fixed=0):
    index = table.rowCount()
    table.insertRow(index)
    for j, value in enumerate(values):
        item = Q.QTableWidgetItem("" if value is None else str(value))
        if j < fixed:
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
        table.setItem(index, j, item)


def _lines(table):
    for i in range(table.rowCount()):
        yield [table.item(i, j).text().strip() for j in range(table.columnCount())]


class InstalledDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("ANVIL  /  HELIX installed assembly")
        self.resize(1330, 840)
        self.kit = self.review = self.mode = self.inherited = None
        self.linked_pressure = None
        self.surfaces = {}
        self.closed = self.closing = False
        self.fields = {}
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.messages = queue.SimpleQueue()
        self.cancel = threading.Event()
        layout = Q.QVBoxLayout(self)
        split = Q.QSplitter()
        layout.addWidget(split, 1)
        self.tabs = Q.QTabWidget()
        split.addWidget(self.tabs)
        self.tabs.setMinimumWidth(405)
        self.tabs.tabBar().setStyleSheet("QTabBar::tab { padding: 5px 6px; }")
        setup = Q.QWidget()
        scroll = Q.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(setup)
        self.tabs.addTab(scroll, "Study")
        form = self.form = Q.QFormLayout(setup)
        form.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        form.addRow(self.button("Open HELIX STEP kit...", self.choose))
        form.addRow(label("Select a kit containing load-path.json. The smaller wing study remains available under Structural load path."))
        self.source = label("No kit selected", "readout")
        form.addRow(self.source)
        self.clamp = Q.QComboBox()
        self.clamp.currentIndexChanged.connect(self.invalidate)
        form.addRow("Fixed member", self.clamp)
        form.addRow(label("Leave centre and radius blank to restrain the whole member. Otherwise fix nodes inside the sphere."))
        for key, title, value in (
                ("centre", "Centre XYZ [mm]", ""), ("radius", "Radius [mm]", ""),
                ("size", "Target size [mm]", "14"), ("case_name", "Load case", ""),
                ("gravity", "Gravity XYZ [m/s²]", "0, 0, -9.80665"),
                ("frame", "Frame XYZ [m/s²]", "0, 0, 0"), ("origin", "Moment origin [m]", "0, 0, 0"),
                ("bond", "Effective bond modulus [Pa]", "1e8"), ("bolt", "Per fastener [N/m]", "1e7")):
            field = self.fields[key] = Q.QLineEdit(value)
            field.textChanged.connect(self.invalidate)
            form.addRow(title, field)
            if key == "frame":
                self.load_factor = label("", "readout")
                form.addRow(self.button("Set vertical load factor...", self.set_factor), self.load_factor)
                for axis in ("gravity", "frame"):
                    self.fields[axis].textChanged.connect(self.factor_readout)
                self.factor_readout()
        self.fields["case_name"].setMaxLength(80)
        self.fields["case_name"].setPlaceholderText("e.g. Pull-up, 2 g")
        form.addRow(label("Linear static screening with compliant connectors. Select element order and local targets on Mesh. Review the example stiffnesses. Hardware and adhesive mass are excluded. Review any equipment separately."))
        self.cards = self.table("Members", ["Part", "Card", "E [GPa]", "ν", "kg/m³", "Total force XYZ [N]"],
            "Edit assignments here for this study. Missing elastic values block analysis. The force column distributes a total by member mass.")
        self.tabs.widget(1).layout().addWidget(self.button(
            "Fill blank stiffness from selected FOUNDRY row...", self.fill_stiffness))
        self.seats = self.table("Seats", ["Part A", "Part B", "N/m", "Range [mm]"],
            "These additional locked joints are proposals. Check clearance, load transfer and each named pair. They idealize the neutral controls, spar seats and tail attachments.")
        tools = Q.QHBoxLayout()
        tools.addWidget(self.button("Add pair", lambda: _row(self.seats, ["", "", 1.e8, 8.])))
        tools.addWidget(self.button("Remove pair", self.remove_seat))
        self.tabs.widget(2).layout().addLayout(tools)
        self.equipment = EquipmentPage(self.invalidate)
        self.tabs.addTab(self.equipment, "Equipment")
        self.review_equipment = self.button("Review equipment", lambda: self.tabs.setCurrentWidget(self.equipment))
        form.insertRow(3, self.review_equipment)
        self.review_equipment.hide()
        self.wall = Q.QWidget()
        self.tabs.addTab(self.wall, "WHISPER")
        flight = Q.QFormLayout(self.wall)
        flight.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        self.pressure = Q.QCheckBox("Include steady wall pressure")
        self.pressure.toggled.connect(self.invalidate)
        flight.addRow(self.pressure)
        self.footprints = Q.QPlainTextEdit("{}")
        self.footprints.setMaximumHeight(100)
        self.footprints.textChanged.connect(self.invalidate)
        from . import surface_editor
        flight.addRow(surface_editor.button(self,"footprints",self.footprints))
        flight.addRow("Planar pressure footprints [mm]", self.footprints)
        flight.addRow(label("Declare one rectangle per marker. Without footprints, coverage stays unverified."))
        flight.addRow(label("Use a verified bundle, completed SI Euler capsule or retained run. "
                            "Enter the primary marker first. Additional markers must belong to this flight."))
        flight.addRow(self.button("Use linked WHISPER flight", self.use_current))
        self.pressure_note = label("", "readout")
        flight.addRow(self.pressure_note)
        flight.addRow(self.button("Choose WHISPER source...", self.choose_pressure))
        for key, title, value in (("source", "Evidence folder", ""), ("walls", "Wall markers", "aircraft"),
                                  ("reference", "Opposing pressure [Pa]", "101325"),
                                  ("gap", "Maximum gap [mm]", "0.5"), ("cosine", "Minimum normal cosine", "0.5"),
                                  ("targets", "Receiving parts", "")):
            field = self.fields[key] = Q.QLineEdit(value)
            field.textChanged.connect(self.invalidate)
            flight.addRow(title, field)
        self.fields["source"].textChanged.connect(self.detach_pressure)
        self.detach_pressure()
        flight.addRow(label("Use comma-separated exact names. Empty targets require all skins and controls. "
                            "Inspect the projected area, offsets and directions. A larger gap may connect "
                            "a nearby surface. The applied pressure excludes viscous shear."))
        mesh = Q.QWidget()
        mesh_scroll = Q.QScrollArea()
        mesh_scroll.setWidgetResizable(True)
        mesh_scroll.setWidget(mesh)
        self.tabs.addTab(mesh_scroll, "Mesh")
        meshing = Q.QFormLayout(mesh)
        meshing.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        self.order = Q.QComboBox()
        self.order.addItem("Linear tetrahedra · C3D4", "C3D4")
        self.order.addItem("Quadratic tetrahedra · C3D10", "C3D10")
        self.order.currentIndexChanged.connect(self.invalidate)
        meshing.addRow("Element type", self.order)
        meshing.addRow(label("Set the global target on Study. Leave a local size blank to disable it. "
                             "Radii extend from wing-root contact samples or along drilled bore paths. "
                             "Where regions overlap the smallest target applies."))
        for key, title, value in (
                ("root_mm", "Wing-root size [mm]", ""), ("root_radius_mm", "Contact radius [mm]", "10"),
                ("bore_mm", "Bore size [mm]", ""), ("bore_radius_mm", "Bore radius [mm]", "4")):
            field = self.fields[key] = Q.QLineEdit(value)
            field.textChanged.connect(self.invalidate)
            meshing.addRow(title, field)
        meshing.addRow(label("Quadratic elements use straight edges and shared midpoints. Above 260,000 nodes "
                             "select a trusted 64-bit oneMKL runtime or set ANVIL_MKL_RT before launch. "
                             "The runtime selection lasts for this window only."))
        self.runtime = None
        self.solver_label = label("Use environment or SciPy")
        meshing.addRow(self.button("Choose oneMKL library…", self.choose_solver))
        meshing.addRow(self.solver_label)
        self.focus_case = None
        self.keep_focus = Q.QCheckBox("Keep this local field on the next preview")
        self.keep_focus.toggled.connect(self.invalidate)
        self.focus_info = label("")
        meshing.addRow(self.focus_info)
        meshing.addRow(self.keep_focus)
        self.keep_focus.hide()
        self.focus_info.hide()
        meshing.addRow(label("Local convergence study", "readout"))
        meshing.addRow(label("Select a member in the viewer or leave All to use the highest stress outside pins "
                             "and spar stock. Two new solves keep the original peak location and loading fixed. "
                             "Set the change limit on Strength. Apply any pending limit edits before starting."))
        self.peak_sizes = {}
        for key, title, default in (("radius_mm", "Review radius [mm]", 12.),
                                    ("first_mm", "First size [mm]", 3.),
                                    ("second_mm", "Final size [mm]", 1.5)):
            value = self.peak_sizes[key] = Q.QDoubleSpinBox()
            value.setRange(.2, 200. if key == "radius_mm" else 100.)
            value.setValue(default)
            meshing.addRow(title, value)
        self.refine_button = self.button("Refine and compare two more meshes...", self.refine_peak)
        self.refine_button.setEnabled(False)
        meshing.addRow(self.refine_button)
        meshing.addRow(label("Review Mesh mean ratio and Median edge in the viewer. Reopen the original "
                             "study to start another series."))
        joint_page = Q.QWidget()
        joint_scroll = Q.QScrollArea()
        joint_scroll.setWidgetResizable(True)
        joint_scroll.setWidget(joint_page)
        self.tabs.addTab(joint_scroll, "Joints")
        detail = Q.QFormLayout(joint_page)
        detail.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        self.bearing = Q.QCheckBox("Distribute bearing over drilled bore walls")
        self.bond = Q.QCheckBox("Distribute adhesive over measured contact areas")
        for box in (self.bearing, self.bond):
            box.toggled.connect(self.invalidate)
            detail.addRow(box)
        detail.addRow(label("Use machined holes for bearing and a new HELIX STEP kit for adhesive sampling. "
                            "The linear pin assumes axial retention and radial contact in both directions. "
                            "It excludes clearance, preload and friction. Both options off preserves the original springs."))
        self.face_patches = Q.QPlainTextEdit("{}")
        self.face_patches.setMaximumHeight(115)
        self.face_patches.textChanged.connect(self.invalidate)
        detail.addRow(surface_editor.button(self,"face_patches",self.face_patches))
        detail.addRow("Finite face joints (JSON)", self.face_patches)
        detail.addRow(label("Optional. Map joint labels to centre_mm, normal_a and rectangle_mm for bonds "
                            "or radii_mm for seats. Both faces must coincide. Leave {} for legacy springs."))
        from .fitted_interfaces import JointReview
        self.interface = Q.QGroupBox("Review load paths and joints")
        self.interface.setCheckable(True)
        self.interface.setChecked(False)
        self.interface.toggled.connect(self.invalidate)
        options = Q.QFormLayout(self.interface)
        self.moving = Q.QCheckBox("Couple multi-patch mounts to moving supports")
        self.moving.toggled.connect(self.invalidate)
        options.addRow(self.moving)
        self.joint_inputs = {}
        for key, title in (("root_bond_pa", "Wing-root bond [Pa]"),
                           ("root_spread_mm", "Root footprint cap [mm]"),
                           ("service_radius_mm", "Hatch search [mm]"),
                           ("preload_n", "Preload per bolt [N]"), ("friction", "Friction coefficient")):
            control = self.joint_inputs[key] = Q.QLineEdit()
            default = getattr(JointReview(), key)
            control.setText("" if default is None else str(default))
            control.textChanged.connect(self.invalidate)
            options.addRow(title, control)
        options.addRow(label("Leave the footprint blank for point samples. A radius cap spreads root transfer "
                             "in the span-normal plane. Check contact coverage and compare with a second cap. "
                             "Use separately from distributed adhesive."))
        options.addRow(label("Blank root modulus uses Study. Enter preload only for drilled bearing. "
                             "Clearance and friction are demand checks on the linear solution."))
        detail.addRow(self.interface)
        detail.addRow(label("Local through-wall refinement", "readout"))
        detail.addRow(label("Choose a skin and enter a short line in aircraft coordinates. Place each endpoint "
                            "outside the material, crossing one wall near its normal. The longest cell crossing "
                            "must fit within one requested interval. The check applies along this line only."))
        self.probe_part = Q.QComboBox()
        self.probe_part.addItem("Off")
        self.probe_part.currentIndexChanged.connect(self.invalidate)
        detail.addRow("Skin", self.probe_part)
        for key, title, value in (("probe_a", "Start XYZ [mm]", ""), ("probe_b", "End XYZ [mm]", ""),
                                  ("probe_r", "Refinement radius [mm]", "4"), ("probe_n", "Intervals (2–8)", "3")):
            field = self.fields[key] = Q.QLineEdit(value)
            field.textChanged.connect(self.invalidate)
            detail.addRow(title, field)
        self.confirm = Q.QCheckBox("I reviewed the restraints, materials and locked seats")
        self.confirm.toggled.connect(self.consent)
        form.addRow(self.confirm)
        self.build = self.button("Preview installed loads...", self.preview)
        form.addRow(self.build)
        view = Q.QWidget()
        panel = Q.QVBoxLayout(view)
        split.addWidget(view)
        split.setSizes([572, 758])
        self.plot = QtInteractor(view, auto_update=False, multi_samples=0)
        self.plot.set_background("#121820")
        panel.addWidget(self.plot.interactor, 3)
        mesh_view = Q.QHBoxLayout()
        self.member = Q.QComboBox()
        self.member.currentIndexChanged.connect(self.focus_member)
        self.edges = Q.QCheckBox("Show mesh edges")
        self.edges.toggled.connect(self.paint)
        mesh_view.addWidget(self.member, 1)
        mesh_view.addWidget(self.edges)
        panel.addLayout(mesh_view)
        self.field = Q.QComboBox()
        self.field.setMinimumContentsLength(19)
        self.field.setSizeAdjustPolicy(Q.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.field.currentIndexChanged.connect(self.paint)
        self.glass = Q.QCheckBox("Transparent skins")
        self.glass.setChecked(True)
        self.glass.toggled.connect(self.paint)
        options = Q.QHBoxLayout()
        options.addWidget(self.field)
        options.addWidget(self.glass)
        self.solve_button = self.button("Solve preview", self.solve)
        self.compare_button = self.button("Compare mesh...", lambda: self.open_result(True))
        self.verify_button = Q.QPushButton("Verify")
        menu = Q.QMenu(self.verify_button)
        for title, mode in (("Mesh, loads and energy", "verify"), ("Compare with CalculiX 2.23", "crosscheck"),
                            ("Clearance contact trial", "contact"),
                            ("Halve stiffnesses separately", "sensitivity")):
            menu.addAction(title).triggered.connect(lambda _checked=False, m=mode: self.verify(m))
        menu.addAction("Compare joint coupon CSV...").triggered.connect(self.compare_coupon)
        self.verify_button.setMenu(menu)
        for widget in (self.solve_button, self.verify_button, self.compare_button, self.button("Reopen...", self.open_result)):
            options.addWidget(widget)
        panel.addLayout(options)
        self.report = Q.QPlainTextEdit()
        self.report.setReadOnly(True)
        panel.addWidget(self.report, 1)
        bottom = Q.QHBoxLayout()
        layout.addLayout(bottom)
        self.status = label("Select a STEP kit or reopen a study.", "readout")
        bottom.addWidget(self.status, 1)
        self.assembly = scene.AssemblyPage(self)
        self.tabs.insertTab(1, self.assembly, "Assembly")
        self.strength = StrengthPage(self)
        self.tabs.addTab(self.strength, "Strength")
        from .fitted_program_ui import Studies
        self.program = Studies(self)
        self.tabs.addTab(self.program, "Studies")
        from .fitted_conditions_ui import LoadsPage
        self.conditions = LoadsPage(self)
        self.tabs.insertTab(2, self.conditions, "Loads")
        self.stop = self.button("Cancel run", self.cancel.set)
        self.portable = self.button("VALINOR study…", self.portable_study)
        bottom.addWidget(self.portable)
        bottom.addWidget(self.stop)
        self.busy(False)

    def button(self, title, action):
        item = Q.QPushButton(title)
        item.clicked.connect(action)
        return item

    def table(self, title, headings, note):
        page = Q.QWidget()
        box = Q.QVBoxLayout(page)
        box.addWidget(label(note))
        table = Q.QTableWidget(0, len(headings))
        table.setHorizontalHeaderLabels(headings)
        table.itemChanged.connect(self.invalidate)
        box.addWidget(table)
        self.tabs.addTab(page, title)
        return table

    def fill_stiffness(self):
        """Only copy E and nu into untouched blanks with the identical pinned card."""
        from .helix_connections import Card
        selected = self.cards.currentRow()
        rows = list(_lines(self.cards))
        if selected < 0:
            self.status.setText("Select a member with reviewed elastic values first.")
            return
        name, title, e, nu, rho, _ = rows[selected]
        source = self.original.get(name, {})
        ref = (source.get("foundry") or {}).get("ref") or {}
        if (not all(ref.get(k) for k in ("id", "revision", "digest")) or title != source.get("name")
                or rho != str(source.get("density_kg_m3"))):
            self.status.setText("Select an unchanged FOUNDRY name and density with a pinned revision.")
            return
        try:
            Card(name=title, E_GPa=e, nu=nu, density_kg_m3=rho)
        except ValueError:
            self.status.setText("Enter valid E and Poisson ratio values on the selected member.")
            return
        targets = [i for i, (part, label_text, young, ratio, density, _) in enumerate(rows)
                   if self.original.get(part) == source and (label_text, density) == (title, rho)
                   and not young and not ratio]
        if not targets:
            self.status.setText("No matching members with both elastic fields blank.")
            return
        prompt = (f"Use E = {e} GPa and Poisson ratio = {nu} from {name} for {len(targets)} more "
                  f"members with {title}? These are study overrides. The FOUNDRY record stays unchanged.")
        if Q.QMessageBox.question(self, "Apply stiffness to matching members", prompt,
                                  Q.QMessageBox.Yes | Q.QMessageBox.No, Q.QMessageBox.No) == Q.QMessageBox.Yes:
            for row in targets:
                self.cards.item(row, 2).setText(e)
                self.cards.item(row, 3).setText(nu)
            self.status.setText(f"Applied elastic overrides to {len(targets)} additional members.")

    def remove_seat(self):
        if self.seats.currentRow() >= 0:
            self.seats.removeRow(self.seats.currentRow())
            self.invalidate()

    def choose(self):
        folder = Q.QFileDialog.getExistingDirectory(self, "Select HELIX STEP kit")
        if folder:
            try:
                self.load(folder)
            except Exception as exc:
                self.status.setText(str(exc))

    def load(self, folder, captured=None):
        kit = read_kit(folder)
        if captured and kit["step_sha256"] != captured.reviewed_step_sha256:
            raise ValueError("The STEP kit changed while opening this study.")
        display = surfaces(folder, kit)
        self.invalidate()
        self.inherited = None
        self.detach_pressure()
        self.fields["case_name"].setText(captured.case_name if captured else "")
        self.face_patches.setPlainText(json.dumps(captured.model_dump(mode="json")["face_patches"]
                                                 if captured else {}, indent=2))
        self.surfaces = display
        self.kit, self.folder = kit, str(folder)
        self.focus_case = focus = captured.focus if captured else None
        self.keep_focus.setChecked(focus is not None)
        self.keep_focus.setVisible(focus is not None)
        self.focus_info.setVisible(focus is not None)
        self.peak_sizes["radius_mm"].setEnabled(focus is None)
        self.refine_button.setText("Continue at the captured point..." if focus else "Refine and compare two more meshes...")
        if focus:
            self.peak_sizes["radius_mm"].setValue(focus.radius_mm)
        if focus:
            xyz = ", ".join(f"{v:.4g}" for v in focus.centre_mm)
            self.focus_info.setText(f"{focus.part} at ({xyz}) mm. Radius {focus.radius_mm:g} mm, "
                                    f"local size {focus.target_mm:g} mm. Choose two smaller sizes to continue here.")
        self.pressure.setChecked(False)
        self.footprints.setPlainText(json.dumps(captured.flight.model_dump(mode="json")["footprints"] if captured and captured.flight else {}))
        self.fields["source"].clear()
        self.clamp.clear()
        self.probe_part.clear()
        self.probe_part.addItem("Off")
        from .fitted_interfaces import JointReview
        options = captured.interfaces if captured else None
        self.interface.setChecked(bool(options))
        settings = options or JointReview()
        self.moving.setChecked(settings.flexible_mounts)
        for key, control in self.joint_inputs.items():
            value = getattr(settings, key)
            control.setText("" if value is None else str(value))
        self.bond.setChecked(False)
        self.bearing.setChecked(False)
        self.cards.setRowCount(0)
        self.seats.setRowCount(0)
        self.equipment.populate(kit, captured)
        self.conditions.populate(kit, captured)
        inv = kit["installation"]
        count, cuts = len(inv["equipment"]), len(inv["excluded_cuts"])
        self.review_equipment.setVisible(bool(count or cuts))
        self.review_equipment.setText(f"Review equipment ({count}) and omitted skin edits ({cuts})")
        self.original = source_cards(kit)
        self.card_evidence = captured.card_evidence if captured else {}
        pending = 0
        for p in kit["parts"]:
            n = p["name"]
            self.clamp.addItem(n)
            if p["role"] == "skin":
                self.probe_part.addItem(n, n)
            c = self.original.get(n, {})
            if captured and n in captured.overrides:
                c = captured.overrides[n].model_dump()
            pending += c.get("E_GPa") is None or c.get("nu") is None
            force = captured.forces_n.get(n, (0, 0, 0)) if captured else (0, 0, 0)
            _row(self.cards, [n, c.get("name"), c.get("E_GPa"), c.get("nu"),
                              c.get("density_kg_m3"), ", ".join(map(str, force))], 1)
        self.clamp.setCurrentIndex(-1)
        for z in (captured.seats if captured else proposed_seats(kit)):
            _row(self.seats, [z.a, z.b, z.total_n_m, z.search_mm])
        for table in (self.cards, self.seats):
            table.resizeColumnsToContents()
        self.source.setText(f'{Path(folder).name}  /  {len(kit["parts"])} solids  /  {len(kit["contacts"])} joints')
        if kit["service"]:
            self.source.setText(self.source.text()+"\nMachined service regions. Review hatch attachments on Seats.\n"+
                                "\n".join(r["name"]+" on "+r["skin"]+(" with integral rim" if r.get("rim") else "")
                                          for r in kit["service"]))
        if not captured:
            self.show_structure()
        self.status.setText(f"Choose a support and review Seats. {pending} incomplete assignments under Members.")

    def show_structure(self):
        self.member.blockSignals(True)
        self.member.clear()
        self.member.addItem("All structural members")
        for part in self.kit["parts"]:
            self.member.addItem(part["name"], part["name"])
        self.member.blockSignals(False)
        self.field.blockSignals(True)
        self.field.clear()
        self.field.addItem("HELIX surfaces" if self.surfaces else "Preview required")
        self.field.blockSignals(False)
        self.assembly.populate()
        self.paint()
        if self.surfaces:
            self.plot.view_isometric()
            scene.fit(self)
            self.report.setPlainText("HELIX assembly preview    /    metres\n"
                "Transparent skins expose frames, ribs, spars and access panels. Select Assembly to isolate a member.\n"
                "Review supports, materials and attachments, then preview installed loads on Study.")

    def restore(self, path, setup):
        """Repopulate the editable case from verified, portable inputs."""
        case = Setup.model_validate(setup)
        self.load(path/"kit", case)
        self.order.setCurrentIndex(self.order.findData(case.element_type))
        fields = dict(size=case.size_mm, gravity=case.gravity, frame=case.frame, origin=case.origin_m,
                      bond=case.bond_modulus_pa, bolt=case.fastener_n_m, centre="", radius="")
        self.bearing.setChecked(case.distributed_bearing)
        self.bond.setChecked(case.distributed_bond)
        if case.skin_probe:
            probe = case.skin_probe
            self.probe_part.setCurrentText(probe.part)
            fields.update(probe_a=probe.start_mm, probe_b=probe.end_mm, probe_r=probe.radius_mm,
                          probe_n=probe.intervals)
        else:
            fields.update(probe_a="", probe_b="", probe_r=4., probe_n=3)
        r = case.refinement
        fields.update(root_mm=(r.root_mm or "") if r else "", bore_mm=(r.bore_mm or "") if r else "",
                      root_radius_mm=r.root_radius_mm if r else 10., bore_radius_mm=r.bore_radius_mm if r else 4.)
        if case.supports:
            clamp = case.supports[0]
            self.clamp.setCurrentText(clamp.part)
            if clamp.centre_mm is not None:
                fields.update(centre=clamp.centre_mm, radius=clamp.radius_mm)
        if case.flight:
            wall = case.flight
            self.pressure.setChecked(True)
            fields.update(source=path/"pressure", walls=wall.markers, reference=wall.reference_pa,
                          gap=wall.max_gap_mm, cosine=wall.minimum_cosine, targets=wall.targets)
        for key, value in fields.items():
            text = ", ".join(map(str, value)) if isinstance(value, (tuple, list)) else str(value)
            self.fields[key].setText(text)
        self.confirm.setChecked(False)

    def choose_solver(self):
        selected, _ = Q.QFileDialog.getOpenFileName(
            self, "Select a trusted local Intel oneMKL library", "", "oneMKL (mkl_rt*.dll libmkl_rt.so* libmkl_rt*.dylib)")
        if selected:
            self.runtime = selected
            self.solver_label.setText(selected)

    def factor_readout(self, *_):
        try:
            g, frame = (acceleration(_vector(self.fields[k].text())) for k in ("gravity", "frame"))
            self.load_factor.setText(f"{(frame[2]-g[2])/STANDARD_G:.5g} g along -Z")
        except ValueError:
            self.load_factor.setText("Check XYZ values")

    def set_factor(self):
        try:
            gravity, frame = (acceleration(_vector(self.fields[k].text())) for k in ("gravity", "frame"))
            factor, ok = Q.QInputDialog.getDouble(self, "Vertical maneuver",
                "Apparent acceleration along -Z [g]\n1 g is normal weight. Only frame Z changes.\n"
                "WHISPER pressure stays at the selected flight condition.",
                (frame[2]-gravity[2])/STANDARD_G, -1000., 1000., 5)
            if ok:
                value = vertical_frame(gravity, frame, factor)
                self.fields["frame"].setText(", ".join(map(str, value)))
        except ValueError as exc:
            self.status.setText(str(exc))

    def detach_pressure(self, *_):
        self.linked_pressure = None
        self.pressure_note.setText("Manual evidence. Check the aircraft revision and flight condition.")

    def use_current(self):
        from copy import deepcopy
        try:
            if self.inherited is None:
                raise ValueError("Open the active HELIX assembly to link a flight. For a separate kit, choose evidence manually.")
            self.inherited.check(self.parent().value("step"))
            from .fitted_bridge import current_pressure
            source = current_pressure(self.parent(), self.inherited)
            self.fields["source"].setText(source["evidence"])
            self.linked_pressure = deepcopy(source)
            self.pressure.setChecked(True)
            self.invalidate()
            self.pressure_note.setText("Linked WHISPER run "+source["id"][:12]+". Review wall markers and opposing pressure.")
        except Exception as exc:
            self.status.setText(str(exc))

    def choose_pressure(self):
        folder = Q.QFileDialog.getExistingDirectory(self, "Select WHISPER pressure evidence")
        if folder:
            self.detach_pressure()
            self.fields["source"].setText(folder)
            self.pressure.setChecked(True)

    def settings(self):
        equipment = self.equipment.settings(self.kit)
        forces, overrides = {}, {}
        for n, label_text, E, nu, rho, force in _lines(self.cards):
            if not all([label_text, E, nu, rho]):
                raise ValueError(f"Complete the material for {n} under Members.")
            item = dict(name=label_text, E_GPa=float(E), nu=float(nu), density_kg_m3=float(rho))
            if n in self.card_evidence or any(self.original.get(n, {}).get(k) != v for k, v in item.items()):
                overrides[n] = item
            if force:
                components = _vector(force)
                if len(components) != 3 or any(components):
                    forces[n] = components
        seats = [dict(a=a, b=b, total_n_m=float(k), search_mm=float(r)) for a, b, k, r in _lines(self.seats)]
        values = {k: v.text().strip() for k, v in self.fields.items()}
        if not self.clamp.currentText() and not self.conditions.free.isChecked():
            raise ValueError("Choose a fixed member.")
        support = None if self.conditions.free.isChecked() else dict(part=self.clamp.currentText(), centre_mm=_vector(values["centre"]) or None,
                       radius_mm=values["radius"] or None)
        flight = None
        if self.pressure.isChecked():
            if not values["source"]:
                raise ValueError("Choose a WHISPER source folder.")
            flight = dict(markers=[s.strip() for s in values["walls"].split(",")],
                          reference_pa=values["reference"], max_gap_mm=values["gap"],
                          minimum_cosine=values["cosine"], footprints=json.loads(self.footprints.toPlainText() or "{}"),
                          targets=[s.strip() for s in values["targets"].split(",")] if values["targets"] else [])
        conditions = self.conditions.settings(support)
        local = None
        if values["root_mm"] or values["bore_mm"]:
            local = dict(root_mm=values["root_mm"] or None, bore_mm=values["bore_mm"] or None,
                         root_radius_mm=values["root_radius_mm"] or 10., bore_radius_mm=values["bore_radius_mm"] or 4.)
        probe = None
        if self.probe_part.currentData():
            probe = dict(part=self.probe_part.currentData(), start_mm=_vector(values["probe_a"]),
                         end_mm=_vector(values["probe_b"]), radius_mm=values["probe_r"], intervals=int(values["probe_n"]))
        interfaces = None
        if self.interface.isChecked():
            interfaces = {key: control.text().strip() or None for key, control in self.joint_inputs.items()}
            interfaces["flexible_mounts"] = self.moving.isChecked()
        return Setup(focus=self.focus_case if self.keep_focus.isChecked() else None,
                     face_patches=json.loads(self.face_patches.toPlainText() or "{}"),
                     card_evidence=self.card_evidence,
                     interfaces=interfaces, case_name=values["case_name"], size_mm=values["size"], element_type=self.order.currentData(), refinement=local,
                     distributed_bearing=self.bearing.isChecked(), distributed_bond=self.bond.isChecked(), skin_probe=probe,
                     flight=flight, **conditions, gravity=_vector(values["gravity"]),
                     frame=_vector(values["frame"]), origin_m=_vector(values["origin"]), seats=seats,
                     bond_modulus_pa=values["bond"], fastener_n_m=values["bolt"], overrides=overrides,
                     forces_n=forces, equipment=equipment, reviewed_step_sha256=self.kit["step_sha256"]).model_dump(mode="json")

    def consent(self, *_):
        accepted = self.kit is not None and self.confirm.isChecked() and not self.mode
        self.build.setEnabled(accepted)
        self.solve_button.setEnabled(bool(accepted and self.review and not self.review["solved"]))

    def invalidate(self, *_):
        if not hasattr(self, "confirm"):
            return
        self.confirm.setChecked(False)
        if self.review:
            self.review = None
            self.program.reset(None)
            self.strength.reset()
            self.plot.clear()
            self.report.clear()
            self.show_structure()
            self.busy(False)
            self.status.setText("Inputs changed. Preview the updated assembly.")

    def busy(self, active):
        self.portable.setEnabled(not active)
        self.tabs.setEnabled(not active)
        self.stop.setEnabled(active)
        ready = bool(not active and self.review and self.review["solved"])
        self.compare_button.setEnabled(ready)
        self.verify_button.setEnabled(ready)
        self.refine_button.setEnabled(ready)
        self.consent()

    def preview(self):
        if not self.confirm.isChecked() or not self.kit:
            return
        try:
            settings = self.settings()
            output = Q.QFileDialog.getExistingDirectory(self, "Save a new installed study under")
            if output:
                source = str(Path(self.fields["source"].text().strip()).absolute()) if self.pressure.isChecked() else None
                self.start(dict(mode="preview", kit=self.folder, setup=settings, output=output, pressure_source=source))
        except Exception as exc:
            self.status.setText(str(exc)[:500])

    def portable_study(self):
        if self.mode:
            return
        actions = ["Open from a project copy"]
        if self.review and self.review["solved"]:
            actions.extend(["Save as a new project", "Add to a project copy"])
        choice, ok = Q.QInputDialog.getItem(self, "Installed study", "Closed VALINOR projects", actions, 0, False)
        if not ok:
            return
        try:
            from .valinor import transfer
            from .valinor_study import FORMAT
            from uuid import uuid4
            options = {}
            if choice != "Save as a new project":
                project, _ = Q.QFileDialog.getOpenFileName(self, "Closed project", "", "VALINOR (*.valinor)")
                if not project:
                    return
                listing = transfer("list", project=project)
                options.update(project=project, expected=listing["snapshot"])
            if choice == actions[0]:
                studies = {d["name"]+" / "+d["id"]: d["id"] for d in listing["documents"]
                           if d["format"] == FORMAT and d["owner"] == "anvil.fea"}
                if not studies:
                    raise ValueError("This project has no installed ANVIL studies.")
                name, ok = Q.QInputDialog.getItem(self, "Open", "Installed study", list(studies), 0, False)
                if not ok:
                    return
                parent = Q.QFileDialog.getExistingDirectory(self, "Restore into a new folder under")
                if parent:
                    self.start(dict(mode="open_study", output=str(Path(parent)/("installed-"+uuid4().hex[:16])),
                                    document=studies[name], **options))
            else:
                target, _ = Q.QFileDialog.getSaveFileName(self, "Save new copy with all retained evidence",
                                                          "", "VALINOR (*.valinor)")
                if target:
                    self.verify("save_study", output=target, selected=self.program.record, **options)
        except Exception as exc:
            self.status.setText(str(exc)[:500])

    def open_result(self, compare=False):
        if self.mode:
            return
        path = Q.QFileDialog.getExistingDirectory(self, "Select an installed study directory")
        if path:
            if compare:
                self.verify("compare", other=path)
            else:
                self.start(dict(mode="review", directory=path))

    def refine_peak(self):
        if self.mode or not self.review or not self.review["solved"]:
            return
        if self.strength.limit.isModified() or self.strength.basis.isModified():
            self.status.setText("Apply or clear the pending Strength edit first.")
            return
        parts = self.review["parts"]
        names = [b["name"] for b in self.review["bodies"] if b["role"] not in {"pin", "spar"}]
        name = self.focus_case.part if self.focus_case else self.member.currentData()
        name = name or max(names, key=lambda n: parts[n]["peak_von_mises_pa"], default=None)
        if name not in names or not parts[name]["peak_von_mises_pa"] > 0:
            self.status.setText("Choose a loaded member other than pin or spar stock.")
            return
        sizes = {key: control.value() for key, control in self.peak_sizes.items()}
        bound = self.focus_case.target_mm if self.focus_case else self.review["size_mm"]
        if self.focus_case:
            sizes["radius_mm"] = self.focus_case.radius_mm
        if not (sizes["second_mm"] < sizes["first_mm"] < bound
                and sizes["first_mm"] <= sizes["radius_mm"] <= 18*sizes["second_mm"]):
            self.status.setText("Decrease both sizes from the current target. Use a radius from 1 first size to 18 final sizes.")
            return
        output = Q.QFileDialog.getExistingDirectory(self, f"Save two new studies for {name} under")
        if output:
            self.verify("refine_peak", part=name, output=output,
                        tolerance_percent=self.strength.tolerance.value(), **sizes)

    def accept_peak(self, receipt):
        from .fitted_adaptive import describe
        if not self.review or (receipt["baseline_pin"], receipt["baseline_report"]) != (
                self.review["pin"], self.review["report"]):
            raise ValueError("The original study changed. Reopen it before comparing.")
        local = receipt["local"]
        criteria = self.strength.criteria()
        self.present(receipt, reopen=True)
        self.strength.limits = criteria.allowables
        self.strength.factor.setValue(criteria.safety_factor)
        self.strength.tolerance.setValue(local["tolerance_percent"])
        self.strength.accept_trends(receipt)
        name = local["part"]
        table = self.strength.table
        table.setCurrentCell(next(i for i in range(table.rowCount()) if table.item(i, 0).text() == name), 0)
        self.strength.selection()
        self.member.setCurrentIndex(self.member.findData(name))
        self.field.setCurrentText("von Mises [MPa]")
        self.report.setPlainText(describe(local)+"\n\n"+self.report.toPlainText())
        self.tabs.setCurrentWidget(self.strength)
        folder = Path(receipt["directory"]).parent
        self.status.setText(f'Finest mesh loaded. {len(local["warnings"])} local warnings. See {folder/"comparison.json"}')

    def compare_coupon(self):
        if self.mode or not self.review or not self.review["solved"]:
            return
        import csv
        from .fitted_coupon import validate, describe
        path, _ = Q.QFileDialog.getOpenFileName(self, "Measured force and displacement", "", "CSV (*.csv)")
        if not path:
            return
        limit, ok = Q.QInputDialog.getDouble(self, "Coupon comparison", "Maximum force error [%]", 5., .01, 99.99, 2)
        if not ok:
            return
        try:
            data = validate(path, self.review["connector_settings"], limit)
        except (OSError, ValueError, csv.Error) as exc:
            self.status.setText(str(exc)[:500])
            return
        self.report.appendPlainText(describe(data))
        self.status.setText("Coupon comparison appended. Review the test conditions and maximum errors.")

    def verify(self, mode, **options):
        if self.review and self.review["solved"] and not self.mode:
            self.start(dict(mode=mode, **options, **{k: self.review[k] for k in ("directory", "pin", "report")}))

    def solve(self):
        if self.confirm.isChecked() and self.review and not self.review["solved"]:
            self.start(dict(mode="solve", directory=self.review["directory"], pin=self.review["pin"]))

    def start(self, request):
        if self.mode:
            return
        if request["mode"] in ("preview", "solve") and self.inherited is not None:
            try:
                self.inherited.check(self.parent().value("step"))
                if self.pressure.isChecked() and self.linked_pressure is not None:
                    from .fitted_bridge import current_pressure
                    if current_pressure(self.parent(), self.inherited) != self.linked_pressure:
                        raise ValueError("The linked WHISPER run changed. Select the current flight again.")
            except (OSError, ValueError, AttributeError) as exc:
                self.invalidate()
                self.status.setText(str(exc))
                return
        self.mode = request["mode"]
        self.cancel.clear()
        self.busy(True)
        self.status.setText(dict(preview="Meshing and checking installed loads", solve="Solving all fitted members",
                            save_study="Saving a verified VALINOR project copy",
                            rebuild="Rebuilding mass, stiffness and loading from FOUNDRY cards",
                            open_study="Checking installed attachments and solution",
                            review="Verifying the retained study", compare="Replaying both meshes",
                            member_trends="Replaying three meshes and checking member stress and movement",
                            refine_peak="Remeshing and solving two levels around the original peak",
                            verify="Checking element shape, energy and load balance",
                            crosscheck="Reassembling the installed case in CalculiX",
                            program="Checking the retained assembly and running the selected study",
                            contact="Replaying the baseline and solving unilateral contact",
                            sensitivity="Running separate stiffness perturbations")[self.mode])
        self.timer.start(120)
        q, cancel = self.messages, self.cancel
        runtime = self.runtime
        start_background(lambda: _work(q, cancel, request, runtime))

    def poll(self):
        try:
            receipt, error = self.messages.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        action, self.mode = self.mode, None
        if self.closing:
            self.reject()
            return
        try:
            if error:
                raise ValueError(error)
            if action == "save_study":
                self.status.setText("Saved VALINOR study "+receipt["document"])
            elif action == "open_study":
                selected = receipt.pop("selected")
                self.present(receipt, reopen=True)
                if selected:
                    self.program.restore_record(selected)
                    self.tabs.setCurrentWidget(self.program)
                    self.status.setText("Restored saved results. Review the recorded inputs before a new run.")
            elif action == "program":
                self.program.accept(receipt["program"])
            elif action == "refine_peak":
                self.accept_peak(receipt)
            elif "member_trends" in receipt:
                self.strength.accept_trends(receipt)
                self.status.setText("Three meshes checked. Review flagged members and peak locations on Strength.")
            elif "comparison" in receipt:
                comp = receipt["comparison"]
                self.report.appendPlainText(f'\n{comp["step"].title()} comparison    cells   {comp["cells"]}')
                for k, title in (("max_displacement_m", "Maximum movement"), ("peak_von_mises_pa", "Peak stress")):
                    ratio = comp[k]["change_over_fine"]
                    self.report.appendPlainText(f"{title} change relative to fine   {ratio:.2%}" if ratio is not None
                                                else title+"   zero fine value")
                left, right = comp["levels"]
                diff = comp["change"]
                self.report.appendPlainText(
                    f'Peak moved {diff["peak_shift_m"]*1000:.2f} mm   {left["peak_part"]} to {right["peak_part"]}\n'
                    f'Energy change relative to fine   {diff["external_work_j"]:.2%}\n'
                    f'{len(diff["non_increasing_parts"])} members did not gain cells\n'
                    'Fixed positions at coarse member peaks [mm]   coarse / fine')
                for name, part in left["members"].items():
                    fine = right["members"][name]["probe_displacement_m"]
                    if fine is not None:
                        self.report.appendPlainText(f'{name}   {part["max_displacement_m"]*1000:.5g} / '
                                                    f'{np.linalg.norm(fine)*1000:.5g}')
                self.report.appendPlainText("Only shared nodes are listed. Compare the same bore zones below.")
                for row in (left, right):
                    self.describe(row)
                self.status.setText("Check changes and peak locations. Two meshes cannot establish convergence.")
            elif "verification" in receipt:
                self.describe(receipt["verification"])
                if "crosscheck" in receipt:
                    self.report.appendPlainText("CalculiX 2.23   Same mesh, connection operators and applied loads")
                    for k in ("displacement_m", "von_mises_pa"):
                        entry = receipt["crosscheck"][k]
                        self.report.appendPlainText(f'{k}   relative L2 {entry["relative_l2"]:.3g}   '
                                                    f'largest difference / peak {entry["max_error_over_peak"]:.3g}')
                if "contact" in receipt:
                    from .fitted_contact import describe
                    self.report.appendPlainText(describe(receipt["contact"], receipt["verification"]))
                if "sensitivity" in receipt:
                    self.report.appendPlainText("Half stiffness, one group at a time   movement [mm]   stress [MPa]")
                    for k, item in receipt["sensitivity"]["trials"].items():
                        self.report.appendPlainText(f'{k}   {item["max_displacement_m"]*1000:.5g}   '
                                                    f'{item["peak_von_mises_pa"]*1.e-6:.5g}   {item["peak_part"]}')
                self.status.setText("Verification appended to report. Review mesh sensitivity and support assumptions.")
            else:
                self.present(receipt, reopen=action in ("review", "rebuild"))
        except Exception as exc:
            self.status.setText(str(exc)[:600])
        finally:
            self.busy(False)

    def describe(self, row):
        lines = ["", f'Verification    {row["element_type"]}    {row["size_mm"]:g} mm    {row["cells"]:,} cells    {row["nodes"]:,} nodes',
                 f'Structural mass [kg]   STEP {row["cad_mass_kg"]:.6g}   mesh {row["mesh_mass_kg"]:.6g}'
                 f'   centroid offset {row["cg_offset_m"]*1000:.4g} mm',
                 f'Mean ratio   min {row["min_mean_ratio"]:.4g}   1st percentile {row["p01_mean_ratio"]:.4g}',
                 f'Peak stress    {row["peak_von_mises_pa"]*1.e-6:.5g} MPa   {row["peak_part"]}   '
                 f'XYZ [mm] {np.round(np.array(row["peak_centre_m"])*1000, 3).tolist()}',
                 f'Work [J]   {row["external_work_j"]:.6g}   solids {row["volume_energy_j"]:.6g}'
                 f'   joints {row["connector_energy_j"]:.6g}',
                 f'Relative error   energy {row["relative_energy_error"]:.3g}   stress {row["relative_stress_error"]:.3g}',
                 f'Largest member imbalance   {row["max_part_force_residual_n"]:.3g} N   '
                 f'{row["max_part_moment_residual_nm"]:.3g} N m',
                 f'{row["override_count"]} material overrides   {row["assumed_seats"]} assumed seats',
                 "Member   cells    interior nodes    volume with all nodes on boundary    min mean ratio"]
        source = row["su2"]
        if source:
            message = source.get("unavailable")
            if not message:
                message = (f'Vertex loads vs SU2   {source["force_difference_n"]:.4g} N   '
                           f'{source["moment_difference_nm"]:.4g} N m   at SU2 origin {source["origin_m"]} m')
            lines.insert(-1, message)
        for name, item in row["members"].items():
            lines.append(f'{name}    {item["cells"]:,}    {item["interior_nodes"]:,}    '
                         f'{item["boundary_only_volume_fraction"]:.1%}    {item["mean_ratio_min"]:.4g}')
            for hole, z in item["holes"].items():
                if z["cells"]:
                    lines.append(f'  {hole}   radius {z["radius_m"]*1000:.4g} mm    {z["cells"]} cells'
                                 f'   median edge [mm] {z["median_edge_m"]*1000:.4g}'
                                 f'   RMS / peak [MPa] {z["rms_pa"]*1.e-6:.5g} / {z["peak_pa"]*1.e-6:.5g}')
                else:
                    lines.append("  "+hole+"    no element centres in zone")
        self.report.appendPlainText("\n".join(lines))

    def present(self, receipt, *, reopen=False):
        path = Path(receipt["directory"])
        data = json.loads(_bytes(path/"preview.json", 32*1024**2))["data"]
        if digest(data) != receipt["pin"]:
            raise ValueError("Preview changed during review.")
        case = Setup.model_validate(data["setup"])
        quadratic = case.element_type == "C3D10"
        x = _array(path, "nodes.npy", data["nodes"], np.float64, 3, MAX_NODES if quadratic else 260000)
        t = _array(path, "cells.npy", data["cells"], np.int32, 10 if quadratic else 4, 800000)
        if t.min() < 0 or t.max() >= len(x):
            raise ValueError("Cell index outside the installed mesh.")
        result = path/"solution"
        audit, setup = data["audit"], data["setup"]
        if result.is_dir() != ("report" in receipt):
            raise ValueError("The result changed during review.")
        review = dict(receipt, x=x, cells=t, size_mm=case.size_mm, bodies=data["bodies"], solved=result.is_dir())

        loads = audit.get("member_loads", {})
        review["connector_settings"] = audit["connectors"]
        review["event_labels"] = [f"{i} {e.kind} / {e.part}" for i, e in enumerate(case.events, 1)]
        review["uses_pressure"] = bool(case.flight)
        review["free_flight"] = bool(case.free_flight)
        review.update(card_evidence=case.card_evidence, member_loads=loads, cards=audit["cards"], joints=audit["connectors"],
                      paths=audit.get("load_paths"))

        def vector(values):
            return ", ".join(f"{v:.6g}" for v in values)

        lines = [f'{case.element_type}    {len(x):,} nodes    {audit["parts"]} solids    {len(t):,} cells    {audit["fixed_nodes"]} fixed nodes',
                 f'Meshed mass   {audit["sources"]["mass_kg"]:.5f} kg    Max volume difference   {audit["worst_volume_error"]:.2%}',
                 f'{len(audit["connectors"])} connectors    {audit["connector_sites"]} sites',
                 "Fixed    "+(", ".join(s["part"] for s in setup["supports"]) or "none, inertia relief"),
                 "Total force [N]    "+vector(audit["total"]["force_n"]),
                 "Total moment [N m]    "+vector(audit["total"]["moment_nm"])]
        lines[0:0] = describe_loads(case, audit)
        equipment = audit["sources"].get("equipment")
        if equipment:
            if case.interfaces and case.interfaces.flexible_mounts:
                lines.append("Equipment below uses fixed bases for the preview. See moving supports after solving.")
            lines.extend(report_lines(equipment, audit["sources"]["loaded_mass_kg"]))
            if equipment["applied"]:
                review.update(equipment=equipment["applied"], mounts=case.equipment.mounts)
                lines.append("Choose Equipment mounts to see surface nodes in orange and CGs in cream.")
        if case.refinement:
            lines.append("Local mesh targets [mm]    "+str(setup["refinement"]))
        if case.face_patches:
            lines.append("Finite face transfer / "+", ".join(case.face_patches))
        if case.distributed_bearing or case.distributed_bond:
            lines.append("Distributed transfer    "+", ".join(label for enabled, label in (
                (case.distributed_bearing, "drilled bearing"), (case.distributed_bond, "adhesive")) if enabled))
        if case.skin_probe:
            wall = audit["skin_probe"]
            lines.append(f'{wall["part"]}    {wall["cells"]} cells across {wall["wall_path_mm"]:.4g} mm    '
                         f'longest crossing {wall["largest_chord_mm"]:.4g} mm    '
                         f'{wall["requested_intervals"]} intervals requested')
        options = ["Members"]
        markers = audit["sources"].get("whisper", [])
        if markers:
            packet = json.loads(_bytes(path/"pressure"/"pressure.json", 64*1024**2))
            if digest(packet) != markers[0]["packet_sha256"]:
                raise ValueError("WHISPER field changed after verification.")
            review["wall"] = packet
            review["wall_region"] = case.flight.footprints.get(packet["marker"])
            lines.append("WHISPER evidence    "+packet["source_run_id"])
            for m in markers:
                lines += [f'WHISPER    {m["marker"]}    {m["triangles"]:,} faces    {m["area_m2"]:.6g} m²',
                          f'Offset [mm]    max {m["max_gap_m"]*1000:.4g}    RMS {m["rms_gap_m"]*1000:.4g}'
                          f'    Minimum cosine {m["minimum_cosine"]:.4g}',
                          "Planar footprint checked" if m.get("footprint") else "Coverage unverified. Check the intended loaded area.",
                          "CFD input    "+str(m["source"]), "Mapped to members    "+str(m["mapped"]),
                          "Relative errors    "+str(m["relative_errors"])]
                lines += [f'{name}    {r["area_m2"]:.6g} m²    {r["points"]:,} samples'
                          for name, r in m["coverage"].items()]
        if result.is_dir():
            stored = json.loads(_bytes(result/"report.json", 32*1024**2))
            if stored["preview_sha256"] != receipt["pin"] or digest(stored) != receipt.get("report"):
                raise ValueError("Solution changed during review.")
            review["displacement"] = np.linalg.norm(_array(result, "displacement.npy",
                stored["displacement"], np.float64, 3, len(x)), axis=1)*1000
            review["stress"] = _array(result, "von-mises.npy", stored["stress"],
                                            np.float64, 1, len(t)).ravel()*1.e-6
            r = stored["result"]
            review.update(parts=r["parts"], case_name=case.case_name)
            for body in data["bodies"]:
                start, stop = body["first"], body["stop"]
                peak = start+int(review["stress"][start:stop].argmax())
                r["parts"][body["name"]]["peak_centre_m"] = x[t[peak, :4]].mean(axis=0).tolist()
            for name, row in loads.items():
                row.update(reaction=r["parts"][name]["reaction"], connectors=r["parts"][name]["connectors"])
            review["joints"] = r["connections"]
            for i, s in enumerate(r.get("supports", []), 1):
                lines.append(f'Clamp {i}   {s["part"]}   {s["nodes"]} nodes   '
                             f'{vector(s["force_n"])} N    {vector(s["moment_nm"])} N m')
            lines += ["Support reaction [N]    "+vector(r["reaction"]["force_n"]),
                      "Support moment [N m]    "+vector(r["reaction"]["moment_nm"]),
                      f'Peak displacement   {r["max_displacement_m"]*1000:.6g} mm',
                      "Relative equilibrium errors    "+str(r["relative_errors"]),
                      "", "Member    |    displacement [mm]    |    peak von Mises [MPa]"]
            lines += [f'{k}    {p["max_displacement_m"]*1000:.6g}    {p["peak_von_mises_pa"]*1.e-6:.6g}'
                      for k, p in r["parts"].items()]
            lines += ["", "Connector    |    force on A [N]    |    peak slip [mm]"]
            lines += [f'{v["label"]}    {v["force_on_a_n"]}    {v["peak_slip_m"]*1000:.6g}' for v in r["connections"]]
            if case.distributed_bearing:
                lines.append("Bore walls    joint    member    peak radial traction [MPa]    axial force [N]")
                for item in r["connections"]:
                    for member, side in item.get("members", {}).items():
                        lines.append(f'{item["label"]}    {member}    {side["peak_radial_traction_pa"]*1.e-6:.5g}'
                                     f'    {side["axial_n"]:.5g}')
            options.extend(["Displacement [mm]", "von Mises [MPa]"])
        from .fitted_interfaces import review_lines
        lines.extend(review_lines(audit, r if result.is_dir() else None))
        lines += ["", "Captured setup and material overrides", json.dumps(setup, indent=2),
                  "Member assignments", json.dumps(audit["cards"], indent=2),
                  "Connector assumptions", json.dumps(audit["connectors"], indent=2)]
        if markers:
            options.append("Pressure [Pa] / "+markers[0]["marker"])
        if reopen:
            self.restore(path, setup)
        self.review = review
        self.strength.reset(review if review["solved"] else None)
        self.program.reset(review if review["solved"] else None)
        if loads:
            options.append("Applied loads")
            if review["solved"]:
                options.extend(["Reactions", "Joint resultants"])
        if review.get("equipment"):
            options.append("Equipment mounts")
        options.extend(("Mesh mean ratio", "Median edge [mm]"))
        self.member.blockSignals(True)
        self.member.clear()
        self.member.addItem("All structural members")
        for b in data["bodies"]:
            self.member.addItem(b["name"], b["name"])
        self.member.blockSignals(False)
        self.field.blockSignals(True)
        self.field.clear()
        self.field.addItems(options)
        if loads and not review["solved"]:
            self.field.setCurrentText("Applied loads")
        self.assembly.populate(loads)
        self.field.blockSignals(False)
        self.report.setPlainText("\n".join(lines))
        self.status.setText(f"Captured study    {path}" if not reopen or review["solved"] else
                            "Review the restored inputs and confirm on Study to solve this preview.")
        self.paint()
        self.plot.view_isometric()
        scene.fit(self)

    def focus_member(self, *_):
        if self.kit:
            self.assembly.focus(self.member.currentData())
            self.paint()
            scene.fit(self)

    def paint(self, *_):
        if not self.review:
            self.member.setEnabled(True)
            self.edges.setEnabled(True)
            scene.geometry(self)
            return
        import pyvista as pv
        self.plot.clear()
        r = self.review
        mode = self.field.currentIndex()
        wall = self.field.currentText().startswith("Pressure")
        self.member.setEnabled(not wall)
        self.edges.setEnabled(not wall)
        trial_fields = r.get("study_layers", {})
        layer = trial_fields.get(self.field.currentText())
        if wall:
            if self.member.currentIndex() != 0:
                self.member.blockSignals(True)
                self.member.setCurrentIndex(0)
                self.member.blockSignals(False)
                self.assembly.focus(None)
            packet = r["wall"]
            grid = pv.PolyData.from_regular_faces(np.asarray(packet["points_m"]), np.asarray(packet["triangles"]))
            grid["Gauge pressure [Pa]"] = np.subtract(packet["absolute_pressure_pa"], packet["reference_pressure_pa"])
            self.plot.add_mesh(grid, scalars="Gauge pressure [Pa]", cmap="coolwarm", pickable=False)
            if r.get("wall_region"):
                from .surface_editor import outline
                region=r["wall_region"]
                self.plot.add_lines(outline(region),connected=True,color="#f4a541",width=4)
                area=float(np.prod(np.subtract(region.upper_mm,region.lower_mm)))
                self.plot.add_text(f"{region.member} / mapped {grid.area*1.e6:.6g} of {area:.6g} mm^2",font_size=10)
            else:
                self.plot.add_text("Pressure coverage unverified",font_size=10)
            self.plot.add_axes()
            self.plot.render()
            return
        values = r.get("displacement" if mode == 1 else "stress")
        chosen = self.member.currentData()
        mounting = self.field.currentText() == "Equipment mounts"
        vectors = self.field.currentText() in scene.FIELDS
        for b in r["bodies"]:
            if chosen and b["name"] != chosen:
                continue
            skin = b["role"] in ("skin", "control_surface")
            nodes = slice(b["start"], b["end"])
            cells = slice(b["first"], b["stop"])
            el = r["cells"][cells]-b["start"]
            cell_type = pv.CellType.QUADRATIC_TETRA if el.shape[1] == 10 else pv.CellType.TETRA
            grid = pv.UnstructuredGrid(np.column_stack((np.full(len(el), el.shape[1]), el)).ravel(),
                                       np.full(len(el), cell_type, dtype=np.uint8), r["x"][nodes])
            kw = dict(color=scene.colour(b["role"]))
            if layer is not None:
                title = self.field.currentText()
                if b["name"] in layer:
                    grid.cell_data[title] = np.full(len(el), layer[b["name"]], dtype=float)
                    kw = dict(scalars=title, clim=(0., max(max(layer.values()), 1.e-15)), cmap="viridis")
                else:
                    kw = dict(color="#78838f")
            elif mounting or vectors:
                kw = dict(color="#678599" if skin else "#526578")
            elif self.field.currentText() == "Mesh mean ratio":
                from .fitted_verification import mean_ratio
                grid.cell_data["Mean ratio"] = mean_ratio(r["x"][nodes][el])
                kw = dict(scalars="Mean ratio", clim=(0., 1.), cmap="viridis")
            elif self.field.currentText() == "Median edge [mm]":
                from .solids import EDGES
                x = r["x"][nodes]
                lengths = [np.linalg.norm(x[el[:, i]]-x[el[:, j]], axis=1) for i, j in EDGES]
                grid.cell_data["Median edge [mm]"] = np.median(lengths, axis=0)*1000
                kw = dict(scalars="Median edge [mm]", clim=(0., r["size_mm"]), cmap="viridis")
            elif mode > 0:
                title = self.field.currentText()
                dest = grid.point_data if mode == 1 else grid.cell_data
                dest[title] = values[nodes if mode == 1 else cells]
                kw = dict(scalars=title, clim=(0., max(float(values.max()), 1.e-15)), cmap="viridis")
            if "scalars" in kw:
                kw["scalar_bar_args"] = dict(color="#e5edf6")
            opacity = .2 if not chosen and skin and self.glass.isChecked() else 1.
            if vectors:
                opacity = .10 if skin and self.glass.isChecked() else .48
            self.plot.add_mesh(grid, opacity=opacity,
                                 show_edges=self.edges.isChecked(), edge_color="#131b22",
                               pickable=False, render=False, **kw)
        if chosen and self.field.currentText() == "von Mises [MPa]":
            part = r["parts"][chosen]
            peak = part["peak_von_mises_pa"]*1.e-6
            if peak > 0:
                self.plot.add_point_labels(np.asarray([part["peak_centre_m"]]), [f"Peak cell   {peak:.4g} MPa"],
                    always_visible=True, point_color="#ffbd59", point_size=11, font_size=14,
                    text_color="white", shape_color="#273648", shape_opacity=.95, render=False)
        if mounting:
            show_mounts(self.plot, r, chosen)
        if vectors:
            scene.arrows(self.plot, r, self.field.currentText(), chosen)
        self.plot.add_axes()
        self.plot.render()

    def done(self, result):
        if self.closed:
            return
        if self.mode:
            self.closing = True
            self.cancel.set()
            return
        self.closed = True
        self.timer.stop()
        self.plot.close()
        super().done(result)

    def reject(self):
        self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        self.reject()
        event.ignore() if self.mode else event.accept()
