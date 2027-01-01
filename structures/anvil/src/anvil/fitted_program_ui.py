"""Installed assembly study forms. Each result belongs to one immutable baseline."""
import json

from PySide6 import QtCore, QtWidgets as Q
from .fitted_case import digest


def definitions(review):
    fixture = dict(joint="", source="", hardware_revision="", material_lot="", geometry_and_layup="",
                   temperature_c=None, preload_n=None, fixture_n_mm=None, axis="Z", direction=1,
                   force_uncertainty_n=None, travel_uncertainty_mm=None, limit_n=None, provenance="manufactured")
    trace = dict(specimen="", travel_force=[[None, None] for _ in range(3)])
    properties = {name: dict(material=card.get("name", name), source="", conductivity_w_mk=None,
                             heat_capacity_j_kgk=None, expansion_per_k=None)
                  for name, card in review["cards"].items()}
    for name, evidence in review.get("card_evidence", {}).items():
        doc = evidence["document"]
        for key, dest in (("thermal_conductivity","conductivity_w_mk"),("specific_heat_capacity","heat_capacity_j_kgk")):
            prop = doc["properties"].get(key)
            if prop and name in properties:
                properties[name][dest] = prop["value"]
                properties[name]["source"] = f"FOUNDRY {doc['id']} r{doc['revision']} / review conditions and supply expansion source"
    contacts = {joint["label"]: None for joint in review["connector_settings"]}
    adhesive = [g["label"] for g in review["connector_settings"] if g["kind"] == "adhesive" and g["count"] <= 64]
    choices = {
        "materials": ("FOUNDRY and COREWEAVE substitutions",
            "Apply complete FOUNDRY documents or a retained COREWEAVE zone to C3D4 or straight C3D10 members. "
            "Use one flat member per zone. Confirm installed axes, thickness and area. "
            "Specify transverse properties separately. Original inputs stay intact.",
            [("foundry", "FOUNDRY cards", {}), ("sections", "COREWEAVE zones", {})]),
        "campaign": ("Load combinations and envelopes",
            "Multiply each load family independently. Acceleration includes equipment. "
            "Individual event factors override the family factor by row number starting at 1. "
            "A missing pressure field stays absent. Verify each case against your loading plan.",
            [("cases", "", "cases")]),
        "modes": ("Natural frequencies",
            "Restrained, undamped modes. Include structural density and installed CG point masses. "
            "Pin inertia and equipment rotary inertia are omitted.", [("count", "Modes", 6)]),
        "vibration": ("Harmonic vibration sweep",
            "Excite the complete baseline load pattern at each frequency. Use a positive damping ratio "
            "and amplitude scale. Check compliance recovery and repeat with additional modes.",
            [("count", "Modes", 6), ("damping_ratio", "Damping ratio", float),
             ("scale", "Amplitude scale", float), ("frequencies_hz", "Samples [Hz]", [0., 10., 20., 50.])]),
        "modal_test": ("Compare vibration measurements",
            "Choose the fixture and prestress used for the test. Import signed real shapes on the same "
            "channels in installed mm and consecutive positive peaks in seconds. Use decimal damping "
            "ratios. The mode match uses the modal assurance criterion (MAC). Check ambiguous matches.",
            [("provenance", "Data origin", ("manufactured", "measured")),
             ("source", "Record and calibration", str), ("specimen", "Specimen and revision", str),
             ("fixture", "Supports and loading", str), ("count", "Predicted modes", 6),
             ("prestress_factor", "Prestress multiplier", float),
             ("minimum_mac", "Minimum MAC", float),
             ("frequency_limit_pct", "Frequency error limit [%]", float),
             ("assumed_damping", "Predicted damping ratio", float),
             ("damping_limit", "Absolute damping tolerance", float),
             ("shapes", "Mode shapes", "modal_csv"), ("peaks", "Decay peaks", "modal_csv")]),
        "modal_repeat": ("Repeat vibration measurements",
            "Use two saved modal-test inputs with different source IDs and free decay records. "
            "Keep instrument positions, fixture, preload and acceptance limits unchanged.",
            [("first", "First inputs", {}), ("second", "Second inputs", {}),
             ("max_frequency_change_pct", "Repeat frequency limit [%]", float),
             ("max_damping_change", "Repeat damping limit", float)]),
        "loaded_sweep": ("Prestressed vibration sweep",
            "Scale baseline stress separately from the oscillating force. Each row gives frequency in Hz, "
            "amplitude multiplier and phase in degrees. Use 0 for unloaded stiffness, 1 for baseline preload.",
            [("count", "Modes", 6), ("damping_ratio", "Damping ratio", float),
             ("prestress_factor", "Prestress multiplier", float),
             ("modal_damping", "Damping per mode or []", []),
             ("excitation", "Hz, magnitude, phase", [[0., 1., 0.], [10., 1., 0.]])]),
        "pulse": ("Transient vibration",
            "Start at rest about the chosen equilibrium. Enter signed multipliers on the fixed baseline force "
            "at uniform times starting at zero. Include trailing zeros for free decay.",
            [("count", "Modes", 6), ("damping_ratio", "Damping ratio", float),
             ("prestress_factor", "Prestress multiplier", float), ("step_s", "Step [s]", float),
             ("modal_damping", "Damping per mode or []", []),
             ("multipliers", "Load history", [0., 1., 0., 0., 0.])]),
        "thermal": ("Conduction and thermal expansion",
            "Use whole members as fixed temperature sinks. Enter total distributed power per heated member. "
            "Supply independent joint conductances and sourced isotropic properties. Zero steps for steady "
            "state or up to 240 implicit steps from the reference temperature. Results show thermal stress alone.",
            [("reference_k", "Stress-free [K]", float), ("sink_k", "Sink members [K]", {}),
             ("heat_w", "Power by member [W]", {}), ("conductance_w_k", "Joints [W/K]", contacts),
             ("properties", "Thermal properties", properties), ("steps", "Steps", 0),
             ("step_s", "Step [s] (use 1 for steady)", float)]),
        "environment": ("Convection, radiation and thermal tables",
            "Choose exposed planar faces using outward signed axes and installed positions in mm. "
            "Use kelvin. Optional curves per member replace constant thermal data with rows of "
            "[K, conductivity, specific heat, expansion]. Zero steps selects steady state.",
            [("reference_k", "Stress-free [K]", float), ("sink_k", "Optional sinks [K]", {}),
             ("heat_w", "Power by member [W]", {}), ("conductance_w_k", "Joints [W/K]", contacts),
             ("properties", "Properties and sources", properties),
             ("surfaces", "Exposed faces", [dict(member="", normal="+Z", position_mm=None, ambient_k=None,
                                                  film_w_m2k=None, emissivity=None)]),
             ("curves", "Tables by member", {}), ("steps", "Steps", 0),
             ("step_s", "Step [s] (1 for steady)", float)]),
        "thermal_check": ("Compare installed temperatures",
            "Supply the environment study inputs, independent conductance coupons and readings. "
            "Use step 0 for steady or solved step numbers starting at 1 for transient temperatures.",
            [("environment", "Surface study inputs", {}), ("provenance","Origin",("manufactured","measured")),
             ("specimen","Assembly",str), ("source","Calibration and conditions",str),
             ("temperature_limit_k","Maximum error [K]",float),("conductance_limit_pct","Joint limit [%]",float),
             ("joints","Coupon by joint",{key:dict(specimen="",heat_w=None,drop_k=None,
                                                    uncertainty_w_k=None) for key in contacts}),
             ("readings","Probe readings",[dict(sensor="",member="",point_mm=[0,0,0],step=0,
                                                  temperature_k=None,uncertainty_k=None)])]),
        "buckling": ("Elastic buckling",
            "Find positive multipliers of this restrained load from solid initial stress. "
            "The trial assumes linear joints and proportional loading. Inspect mesh sensitivity.",
            [("count", "Modes", 4)]),
        "failure": ("Composite ply failure",
            "Select a retained laminate, enter in-plane allowables in MPa for each exact material revision "
            "and an applied stress factor. Leave F12 blank for maximum stress or supply normalized F12 on every row for Tsai-Wu. Through-thickness failure "
            "and progressive damage require a separate assessment.",
            [("sections", "COREWEAVE zones", {}), ("limits", "Ply limits", [
                dict(name="", revision="", source="", condition="", xt_mpa=None, xc_mpa=None,
                     yt_mpa=None, yc_mpa=None, s12_mpa=None, f12_normalized=None)]), ("factor", "Factor ≥ 1", float)]),
        "fatigue": ("Isotropic fatigue damage",
            "Use fully reversed proportional loading only. Enter the exact material name shown in Members. "
            "Supply increasing stress amplitudes [MPa] paired with decreasing life [cycles]. "
            "Factors multiply the selected member’s peak von Mises stress. Resolve local peaks first.",
            [("member", "Member", tuple(sorted(review["cards"]))), ("material", "Material", str),
             ("material_revision", "Material revision (required for FOUNDRY)", str),
             ("source", "Curve source and revision", str), ("condition", "Condition", str),
             ("curve", "S-N points", [[None, None], [None, None]]),
             ("lower_cycles", "Lower lives [cycles] or []", []),
             ("blocks", "Duty blocks", [dict(amplitude_factor=None, cycles=None)])]),
        "benchmark": ("Axial benchmark",
            "Independently solve a 10 mm cube under 400 N with both tetrahedron orders. "
            "Compare movement, reaction and strain energy with the closed form.", []),
        "measurements": ("Compare measured displacement",
            "Use installed XYZ coordinates. Match the fixture, load and assembly revision. "
            "Use signed readings and positive absolute tolerances in mm.",
            [("source", "Test source and revision", str), ("fixture", "Fixture and loading", str),
             ("readings", "Readings", "csv")]),
        "joint_fit": ("Freeze joint calibration",
            "Use one joint label and a signed pre-slip branch. Record crosshead travel in mm and force in N. "
            "Export evidence before checking a different specimen.",
            [("fixture", "Test conditions", fixture), ("fit", "Fit specimen", trace)]),
        "joint_check": ("Check joint and fixture",
            "Paste the prior evidence data.results into Frozen fit. Match conditions. Supply two signed "
            "displacement sensors in the same transverse plane. Manufactured checks remain unqualified.",
            [("frozen", "Frozen fit", {}), ("fixture", "Test conditions", fixture),
             ("check", "Check specimen", trace), ("readings", "Sensor pair", "csv")]),
        "routes": ("Load paths and service openings",
            "Check the loss of each joint and member. Hatch bounds come from the mesh. "
            "For openings without a panel supply boxes in installed mm. Each entry needs "
            "name, skin, minimum_mm and maximum_mm. The last two are XYZ arrays. "
            "Intersections are conservative. Check the actual trimmed faces in HELIX.",
            [("boxes", "Optional service boxes", [])]),
        "clamp": ("Clamped bond and friction",
            "Add a self-balanced, constant preload clamp in parallel with one bonded patch. "
            "Use the normal from B toward A. The bond stays elastic after opening. "
            "Check sensitivity to load increments. Enter total clamp stiffnesses.",
            [("joint", "Bond A | B", tuple(adhesive)), ("normal_b_to_a", "Normal XYZ", "xyz"),
             ("preload_n", "Preload [N]", float), ("friction", "Friction coefficient", float),
             ("normal_n_m", "Normal [N/m]", float), ("shear_n_m", "Shear [N/m]", float),
             ("increments", "Load increments", 12)]),
    }
    if review.get("uses_pressure") and not review.get("free_flight"):
        choices["feedback"] = ("Wall feedback sensitivity",
            "Use one retained marker. Enter an assumed gauge pressure change per metre of outward "
            "displacement and a reference length. This is a sensitivity study without live CFD. "
            "A positive slope resists outward movement. The displacement limit is 0.1% of length.",
            [("length_mm", "Reference length [mm]", float), ("slope_pa_m", "Pressure slope [Pa/m]", float),
             ("decision_limit_mm","Peak wall limit [mm], optional","optional_mm"),
             ("relaxation", "Relaxation (0, 1]", float), ("max_iterations", "Iteration limit", 30)])
        choices["retained_flights"] = ("Compare retained flights",
            "Choose a comparison plan containing this exact preview.", [("plan_file","Flight plan",str)])
        choices["wall_replay"] = ("Replay WHISPER wall exchange",
            "Choose the exchange plan for this preview. Replays retained replies without starting CFD.",
            [("plan_file","Exchange plan",str)])
        choices["pressure_balance"] = ("WHISPER load audit",
            "Replay the retained wall evidence and isolate mechanical and pressure loads. "
            "Check the marker transfers, signed reactions and nodal displacement sum on this restrained assembly.", [])
    return choices


def add_rows(parent, value):
    items = value.items() if isinstance(value, dict) else enumerate(value, 1)
    for key, v in items:
        label = str(key).replace("_", " ") if isinstance(key, str) else f"Row {key}"
        if isinstance(v, (dict, list)):
            row = Q.QTreeWidgetItem(parent, [label, f"{len(v)} entries"])
            add_rows(row, v)
        else:
            text = f"{v:.7g}" if isinstance(v, float) else str(v) if v is not None else "Unassessed"
            Q.QTreeWidgetItem(parent, [label, text])


class Studies(Q.QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        layout = Q.QVBoxLayout(self)
        self.kind = Q.QComboBox()
        layout.addWidget(self.kind)
        self.notes = Q.QLabel()
        self.notes.setWordWrap(True)
        layout.addWidget(self.notes)
        self.form = Q.QFormLayout()
        self.form.setRowWrapPolicy(Q.QFormLayout.WrapLongRows)
        container = Q.QWidget()
        container.setLayout(self.form)
        self.scroll = Q.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(container)
        self.scroll.setMinimumHeight(140)
        layout.addWidget(self.scroll, 2)
        actions = Q.QHBoxLayout()
        self.run = Q.QPushButton("Run study")
        self.save = Q.QPushButton("Export evidence…")
        actions.addWidget(self.run)
        self.printable = Q.QPushButton("HTML report…")
        self.printable.clicked.connect(self.report)
        actions.addWidget(self.save)
        actions.addWidget(self.printable)
        layout.addLayout(actions)
        self.tree = Q.QTreeWidget()
        self.tree.setHeaderLabels(["Result", "Value"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnWidth(0, 230)
        self.tree.itemDoubleClicked.connect(self.isolate)
        layout.addWidget(self.tree, 1)
        self.kind.currentIndexChanged.connect(self.choose)
        self.run.clicked.connect(self.submit)
        self.save.clicked.connect(self.export)
        self.reset(None)

    def isolate(self, item, *_):
        if not self.review:
            return
        while item:
            for name in self.review["cards"]:
                if name.replace("_", " ") == item.text(0):
                    idx = self.host.member.findData(name)
                    if idx >= 0:
                        self.host.member.setCurrentIndex(idx)
                    return
            item = item.parent()

    def reset(self, review):
        self.review = review
        self.options = definitions(review) if review else {}
        with QtCore.QSignalBlocker(self.kind):
            self.kind.clear()
            for key, (title, _, _) in self.options.items():
                self.kind.addItem(title, key)
        self.choose()

    def clear(self, *_):
        if getattr(self,"has_film",False):
            self.host.plot.remove_actor("film-preview")
            self.has_film=False
        self.record = None
        self.save.setEnabled(False)
        self.printable.setEnabled(False)
        review = self.host.review
        if review and review.get("study_layers"):
            selector = self.host.field
            if selector.currentText() in review["study_layers"]:
                selector.setCurrentIndex(0)
            with QtCore.QSignalBlocker(selector):
                for title in review.pop("study_layers"):
                    index = selector.findText(title)
                    if index >= 0:
                        selector.removeItem(index)
        self.tree.clear()

    def choose(self, *_):
        self.clear()
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        self.widgets = {}
        key = self.kind.currentData()
        self.run.setEnabled(bool(key))
        self.scroll.setVisible(bool(key and self.options[key][2]))
        if not key:
            self.notes.setText("Solve or reopen an installed assembly to run a study.")
            return
        _, note, fields = self.options[key]
        self.notes.setText(note)
        for name, label, spec in fields:
            if name in ("limits", "blocks", "curve"):
                from .fitted_evidence_ui import DataTable
                widget = DataTable(name, spec)
                widget.changed.connect(self.clear)
                read = widget.values
            elif spec in ("csv", "modal_csv"):
                from .fitted_validation import HEADER
                if spec == "modal_csv":
                    from . import fitted_modal_test
                    header = fitted_modal_test.HEADER if name == "shapes" else fitted_modal_test.PEAKS
                else:
                    header = HEADER
                widget = Q.QPlainTextEdit(",".join(header)+"\n")
                widget.setMaximumHeight(130)
                widget.textChanged.connect(self.clear)
                button = Q.QPushButton("Read instrument CSV…")
                button.clicked.connect(lambda _, w=widget: self.csv(w))
                self.form.addRow(button)
                read = widget.toPlainText
            elif spec == "cases":
                from .fitted_campaign_ui import CaseTable
                widget = CaseTable(self.review)
                widget.changed.connect(self.clear)
                read = widget.values
            elif isinstance(spec, tuple):
                widget = Q.QComboBox()
                widget.addItems(spec)
                widget.currentIndexChanged.connect(self.clear)
                if not spec:
                    widget.addItem("Unavailable on this model")
                    self.run.setEnabled(False)
                read = widget.currentText
            elif isinstance(spec, (dict, list)):
                widget = Q.QPlainTextEdit(json.dumps(spec, indent=2))
                widget.setMaximumHeight(140)
                widget.textChanged.connect(self.clear)
                read = lambda w=widget: json.loads(w.toPlainText())
                if name in ("surfaces","readings"):
                    from . import surface_editor
                    self.form.addRow(surface_editor.button(self,name,widget))
                    if name=="surfaces":
                        preview=Q.QPushButton("Preview exposed area")
                        preview.clicked.connect(lambda:surface_editor.show_film(self))
                        self.form.addRow(preview)
                if name in ("foundry", "sections"):
                    button = Q.QPushButton("Assign to member…")
                    button.clicked.connect(lambda _, k=name, w=widget: self.assign(k, w))
                    self.form.addRow(button)
                    if name == "foundry":
                        rebuild = Q.QPushButton("Rebuild baseline with these cards…")
                        rebuild.clicked.connect(self.rebuild)
                        self.form.addRow(rebuild)
            else:
                widget = Q.QLineEdit()
                widget.textChanged.connect(self.clear)
                if name == "plan_file":
                    choose = Q.QPushButton("Choose saved plan")
                    choose.clicked.connect(lambda _, w=widget: w.setText(
                        Q.QFileDialog.getOpenFileName(self,"Retained plan","","JSON (*.json)")[0] or w.text()))
                    self.form.addRow(choose)
                if spec == "optional_mm":
                    read = lambda w=widget: float(w.text()) if w.text().strip() else None
                elif spec == "xyz":
                    widget.setPlaceholderText("X, Y, Z")
                    read = lambda w=widget: [float(v) for v in w.text().replace(",", " ").split()]
                elif isinstance(spec, int):
                    widget.setText(str(spec))
                    read = lambda w=widget: int(w.text())
                else:
                    read = lambda w=widget, fn=spec: fn(w.text().strip())
            self.form.addRow(label, widget)
            self.fields[name] = read
            self.widgets[name] = widget

    def restore_record(self, receipt):
        """Restore the submitted values before exposing the saved result or its layers."""
        data = receipt["data"]
        index = self.kind.findData(data["study"])
        if index < 0 or digest(data) != receipt["sha256"]:
            raise ValueError("Unknown or changed installed review.")
        self.kind.setCurrentIndex(index)
        options = {"pulse":"modal_damping", "loaded_sweep":"modal_damping",
                   "fatigue":"lower_cycles", "feedback":"decision_limit_mm"}
        legacy = (data["study"] in options
                  and set(self.fields)-set(data["inputs"]) == {options[data["study"]]}
                  and set(data["inputs"]) <= set(self.fields))
        if not legacy and set(data["inputs"]) != set(self.fields):
            raise ValueError("Saved inputs require a different version of the study controls.")
        for name, value in data["inputs"].items():
            widget = self.widgets[name]
            if isinstance(widget, Q.QLineEdit):
                widget.setText(", ".join(map(str, value)) if isinstance(value, list) else "" if value is None else str(value))
            elif isinstance(widget, Q.QPlainTextEdit):
                widget.setPlainText(value if isinstance(value, str) else json.dumps(value, indent=2))
            elif isinstance(widget, Q.QComboBox):
                widget.setCurrentText(value)
            elif name == "cases":
                widget.table.setRowCount(0)
                for row in value:
                    widget.add_case(row)
            else:
                widget.table.setRowCount(len(value))
                for i, row in enumerate(value):
                    values = [row.get(k) if k=="f12_normalized" else row[k] for k in widget.keys] if isinstance(row, dict) else row
                    for j, item in enumerate(values):
                        widget.table.setItem(i, j, Q.QTableWidgetItem("" if item is None else str(item)))
        if digest({k: read() for k, read in self.fields.items()}) != digest(data["inputs"]):
            raise ValueError("Reopened controls cannot represent the recorded inputs.")
        self.accept(receipt)

    def csv(self, editor):
        from .beam_archives import _bytes
        from pathlib import Path
        path, _ = Q.QFileDialog.getOpenFileName(self, "Read instrument data", "", "CSV (*.csv)")
        if path:
            try:
                editor.setPlainText(_bytes(Path(path), 256*1024).decode("utf-8-sig"))
            except (ValueError, OSError) as exc:
                self.host.status.setText(str(exc))

    def report(self):
        if not self.record:
            return
        from .fitted_report import html
        path, _ = Q.QFileDialog.getSaveFileName(self, "Save printable study", "study.html", "HTML (*.html)")
        if path:
            try:
                content = html(self.record)
                with open(path, "x", encoding="utf-8") as stream:
                    stream.write(content)
            except (ValueError, OSError) as exc:
                self.host.status.setText(str(exc))

    def assign(self, kind, editor):
        from .beam_archives import _bytes
        from pathlib import Path
        part, ok = Q.QInputDialog.getItem(self, "Assign material", "Installed member",
                                           [b["name"] for b in self.review["bodies"]], 0, False)
        if not ok:
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, "Material card or retained zone", "", "JSON (*.json);;All files (*)")
        if not path:
            return
        try:
            doc = json.loads(_bytes(Path(path), 1024**2))
            values = json.loads(editor.toPlainText())
            if not isinstance(values, dict) or not isinstance(doc, dict):
                raise ValueError("Use a JSON object.")
            if kind == "sections":
                from .composite_laminates import ZoneSource
                origin = ZoneSource.model_validate(doc.get("origin", doc))
                row = dict(origin=origin.model_dump(mode="json"))
                for k in ("e3_pa", "g13_pa", "g23_pa", "source"):
                    text, ok = Q.QInputDialog.getText(self, "Transverse properties", k)
                    if not ok:
                        return
                    row[k] = text if k == "source" else float(text)
                values[part] = row
            else:
                from skyfall.foundry import Card
                values[part] = Card.from_document(doc).document
            editor.setPlainText(json.dumps(values, indent=2, allow_nan=False))
        except (ValueError, TypeError, ImportError, OSError, KeyError) as exc:
            self.host.status.setText(str(exc)[:400])

    def rebuild(self):
        try:
            if self.fields["sections"]():
                raise ValueError("COREWEAVE sections are static trials. Clear them to rebuild with isotropic cards.")
            cards = self.fields["foundry"]()
            if not isinstance(cards, dict) or not cards:
                raise ValueError("Assign a FOUNDRY card first.")
            output = Q.QFileDialog.getExistingDirectory(self, "Create a new solved baseline under")
            if output:
                self.host.verify("rebuild", documents=cards, output=output)
        except ValueError as exc:
            self.host.status.setText(str(exc))

    def submit(self):
        try:
            values = {}
            for name, read in self.fields.items():
                values[name] = read()
            json.dumps(values, allow_nan=False)
            self.clear()
            self.host.verify("program", study=self.kind.currentData(), inputs=values)
        except (TypeError, ValueError) as exc:
            self.host.status.setText(f"Check {name} / {exc}")

    def accept(self, receipt):
        data = receipt["data"]
        if (not self.review or any(data[k] != self.review[k] for k in ("pin", "report"))
                or data["study"] != self.kind.currentData() or digest(data) != receipt["sha256"]):
            raise ValueError("The selected study has changed.")
        self.clear()
        self.record = receipt
        add_rows(self.tree, data["results"])
        self.tree.expandToDepth(0)
        self.save.setEnabled(True)
        self.printable.setEnabled(True)
        from .fitted_report import layers
        maps = layers(data)
        note = "Study complete. Review assumptions and results on Studies."
        if maps:
            self.review["study_layers"] = maps
            self.host.field.addItems(list(maps))
            self.host.field.setCurrentText(next(iter(maps)))
            note = "Member summary in the viewport. Grey members have no value. Select a member to isolate it."
        self.host.status.setText(note)

    def export(self):
        if not self.record:
            return
        path, _ = Q.QFileDialog.getSaveFileName(self, "Export study evidence", "study.json", "JSON (*.json)")
        if path:
            try:
                with open(path, "x", encoding="utf-8") as stream:
                    json.dump(self.record, stream, allow_nan=False, indent=2)
            except OSError as exc:
                self.host.status.setText(f"Choose a new evidence file / {exc}")
