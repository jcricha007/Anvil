"""Embedded PyVista/Qt 3D workbench; imported only by the explicit GUI entrypoint."""

import os, sys, queue, threading, time, json
from pathlib import Path

os.environ["QT_API"] = "pyside6"
from PySide6 import QtCore, QtGui, QtWidgets as Q
from pyvistaqt import QtInteractor
import pyvista as pv
import numpy as np
from .solids import (
    SolidGeometry,
    SolidMesh,
    SolidCase,
    SolidSupport,
    SolidSurfaceLoad,
    solid_preset,
)
from .models import Material
from .solid_scene import surface_grid, region_surface, picked_region
from .solid_jobs import solid_worker
from .solid_workspace_ui import WORKBENCH_STYLE, actions, button, disclosure, label as ui_label, path_field, section
from .cad_preview_ui import CadView, GeometryProgress
from .background import start_background
from .io import read_utf8_text, write_json_record, case_digest
from .branding import LOGO, LOGO_SIZE, QT_STYLESHEET

PRINT_FIELDS = {"Print utilization": "print_utilization", "Interlayer utilization": "interlayer_utilization",
                "Road angle in bed (deg)": "road_angle_deg"}
FIELDS = {
    "Mesh / faces": None,
    "Displacement magnitude m": "displacement_magnitude_m",
    "Displacement X m": "ux_m",
    "Displacement Y m": "uy_m",
    "Displacement Z m": "uz_m",
    "Nodal von Mises Pa": "nodal_von_mises_pa",
    "Unaveraged Gauss peak VM Pa": "ip_peak_von_mises_pa",
    **{
        f"Nodal stress {k.upper()} Pa": f"nodal_s{k}_pa"
        for k in ["xx", "yy", "zz", "xy", "yz", "zx"]
    },
    **{
        f"Nodal principal {k} Pa": f"nodal_principal_{k}_pa"
        for k in ["max", "mid", "min"]
    },
}


from .eigen_ui import EigenWorkbenchMixin
from .nonlinear_ui import NonlinearWorkbenchMixin
from .prestressed_ui import PrestressedWorkbenchMixin
from .structural_project_ui import StructuralProjectWorkbenchMixin
from .workbench_navigation_ui import WorkbenchNavigationMixin, WorkspacePanels
from .pressure_workflow_ui import PressureWorkbenchMixin


class SolidWorkbench(PressureWorkbenchMixin, WorkbenchNavigationMixin, StructuralProjectWorkbenchMixin, PrestressedWorkbenchMixin, NonlinearWorkbenchMixin, EigenWorkbenchMixin, Q.QMainWindow):
    def open_harmonic_review_ui(self):
        from .harmonic_review_ui import HarmonicReviewDialog
        HarmonicReviewDialog(self).exec()

    def open_forced_dynamics_ui(self):
        from .forced_dynamics_ui import ForcedDynamicsDialog
        ForcedDynamicsDialog(self).exec()

    def open_forced_mode_study_ui(self):
        from .forced_dynamics_ui import ForcedDynamicsDialog
        ForcedDynamicsDialog(self, study=True).exec()

    def open_forced_time_study_ui(self):
        from .forced_dynamics_ui import ForcedDynamicsDialog
        ForcedDynamicsDialog(self, time_study=True).exec()

    def force_current_solid_ui(self):
        try:
            from .forced_dynamics_ui import ForcedDynamicsDialog, default_forced_request
            from .forced_dynamics import ForcedDynamicsRequest
            if self.geometry_dirty:
                raise ValueError("Generate the changed geometry before preparing a force history.")
            data = default_forced_request().model_dump()
            data["case"] = self.active_case().model_dump()
            data["density_kg_m3"] = float(self.value("density"))
            data["modes"] = int(self.value("eigenmodes"))
            data["timeout_s"] = float(self.value("eigentimeout"))
            request = ForcedDynamicsRequest.model_validate(data)
            ForcedDynamicsDialog(self, request=request).exec()
        except Exception as exc:
            self.error(exc)

    def open_transient_thermal_ui(self):
        from .transient_thermal_ui import TransientThermalDialog
        TransientThermalDialog(self).exec()

    def open_thermal_timestep_ui(self):
        from .transient_thermal_ui import TransientThermalDialog
        TransientThermalDialog(self, study=True).exec()

    def open_contact_study_ui(self):
        from .contact_study_ui import ContactStudyDialog
        ContactStudyDialog(self).exec()

    def open_contact_ui(self):
        from .contact_ui import ContactDialog
        ContactDialog(self).exec()

    def __init__(self, *, hosted=False, startup_preset=True):
        super().__init__()
        self._hosted = hosted
        self.setWindowTitle("ANVIL | 3D engineering workbench")
        self.resize(1480, 940)
        self.setMinimumSize(1120, 720)
        self.init_eigen()
        self.mesh = None
        self.case = None
        self.loaded = None
        self.static_summary = ""
        self.mesh_folder = None
        self.selected_region = None
        self.busy = False
        self.mesh_cancel = None
        self.job_started = None
        self.job_action = None
        self.messages = queue.Queue()
        self.controls = []
        self._closing = False
        self._pending_preset = None
        self._pending_mesh = False
        self._first_view = QtCore.QTimer(self)
        self._first_view.setSingleShot(True)
        self._first_view.timeout.connect(self._show_pending_view)
        self.geometry_dirty = False
        self.cad_binding = None
        self.cad_sha = None
        self.print_source = None
        self.surface_preview = None
        self._build()
        self.build_eigen()
        self.build_nonlinear()
        for key in ["length", "width", "height", "radius", "size", "step"]:
            self.inputs[key].textEdited.connect(self.geometry_changed)
        for key in ["shape", "units", "cad_mesh_profile"]:
            self.inputs[key].currentTextChanged.connect(self.geometry_changed)
        for key in ["E", "nu"]:
            self.inputs[key].textEdited.connect(self.material_changed)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self._preset_directory = None
        if startup_preset:
            self.load_vulcan_preset(initial=True)
        self.build_navigation()

    def showEvent(self, event):
        super().showEvent(event)
        self._first_view.start(0)

    def _show_pending_view(self):
        # The parent can receive a live handoff or a solved mesh before first show.
        if self._closing or not self.isVisible() or not self.plotter.isVisible():
            return
        preset, mesh = self._pending_preset, self._pending_mesh
        self._pending_preset = None
        self._pending_mesh = False
        if mesh and self.mesh is not None and not self.geometry_dirty:
            self.redraw(reset_camera=True)
        elif (preset and self.mesh is None and self.cad_binding is None
              and self.value("shape") == "step" and self.value("step") == preset
              and self.surface_preview is None and not self.cad_view.active):
            self.preview_geometry()

    def _build(self):
        self.setStyleSheet(QT_STYLESHEET + WORKBENCH_STYLE)
        container = Q.QWidget()
        self.workspace_layout = Q.QVBoxLayout(container)
        self.workspace_layout.setContentsMargins(8, 4, 8, 4)
        self.setCentralWidget(container)
        splitter = self.workspace_splitter = Q.QSplitter()
        splitter.setChildrenCollapsible(False)
        self.workspace_layout.addWidget(splitter, 1)
        left = Q.QWidget()
        self.model_panel = left
        layout = Q.QVBoxLayout(left)
        layout.setContentsMargins(4, 4, 8, 4)
        layout.setSpacing(5)
        left.setMinimumWidth(300)
        left.setMaximumWidth(430)
        splitter.addWidget(left)
        if not self._hosted:
            title = Q.QLabel("ANVIL  /  3D SOLIDS")
            title.setStyleSheet("font-size:20px;font-weight:bold;color:#ffad66")
            logo = QtGui.QPixmap(str(LOGO))
            if not logo.isNull() and (logo.width(), logo.height()) == LOGO_SIZE:
                title.setPixmap(logo.scaled(110, 80, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
                title.setAccessibleName("ANVIL 3D solids")
                self.setWindowIcon(QtGui.QIcon(logo))
            layout.addWidget(title)
        self.tree = Q.QTreeWidget()
        self.tree.setHeaderLabels(["Model", "Assignment"])
        self.tree.setMaximumHeight(145)
        self.tree.itemClicked.connect(self.tree_selected)
        self.tree_toggle = disclosure("Model tree", self.tree)
        layout.addWidget(self.tree_toggle)
        layout.addWidget(self.tree)
        self.toolbox = WorkspacePanels()
        layout.addWidget(self.toolbox, 1)
        self.inputs = {}
        geo = Q.QWidget()
        form = Q.QFormLayout(geo)
        self.geometry_form = form
        section(form, "Geometry source")
        self._combo(form, "Shape", "shape", ["box", "cylinder", "step", "iges", "brep"])
        for label, key, default in [
            ("Length m", "length", 0.3),
            ("Width m", "width", 0.05),
            ("Height m", "height", 0.05),
            ("Radius m", "radius", 0.025),
        ]:
            self._entry(form, label, key, str(default))
        self._combo(form, "CAD units", "units", ["mm", "m", "cm", "in"])
        self.cad_path_row = path_field(self, form, "CAD file", "step", self.choose_step, browse="Choose CAD…")
        self._button(form, "HELIX printed CAD…", self.open_printed)
        self.primitive_button = self._button(form, "Preview primitive", self.preview_geometry)
        self.inspect_button = self._button(form, "Inspect CAD bodies", self.inspect_cad)
        self.body_title = section(form, "Body selection")
        self._combo(form, "CAD body", "body", ["Automatic: one solid"])
        self.inputs["body"].currentTextChanged.connect(self.geometry_changed)
        self.heal_cad = Q.QCheckBox("Heal CAD, keep small features")
        self.heal_cad.setToolTip("Sew and heal CAD during inspection while keeping small features.")
        form.addRow(self.heal_cad)
        self.controls.append(self.heal_cad)
        self.heal_cad.toggled.connect(self.geometry_changed)
        self.cad_view = CadView(self, form)
        section(form, "Other sources")
        actions(self, form, ("Import file…", lambda: self.show_setup_panel("Import and exchange")),
                ("Vulcan preset", self.load_vulcan_preset))
        self.toolbox.addItem(self.scroll_panel(geo), "1  Geometry")
        mesh_panel = Q.QWidget()
        form = Q.QFormLayout(mesh_panel)
        self.mesh_form = form
        section(form, "Volume mesh")
        self.mesh_target = ui_label("", "readout")
        form.addRow(self.mesh_target)
        self._entry(form, "Mesh size m", "size", "0.025")
        self._combo(form, "CAD mesh profile", "cad_mesh_profile", ["Curved CAD", "Thin features"])
        profile_note = Q.QLabel("Thin features refines curved surfaces and uses straight-sided quadratic elements. Check geometry fidelity and mesh convergence.")
        profile_note.setWordWrap(True)
        self.profile_note = profile_note
        form.addRow(profile_note)
        from .mesh_refinement import BOX_FACES
        self._combo(form, "Refine box face", "refine_region", ["Off", *BOX_FACES])
        self._entry(form, "Size at face [m]", "fine_size", "0.01")
        self._entry(form, "Transition depth [m]", "refine_depth", "0.04")
        self.inputs["refine_region"].currentTextChanged.connect(self.geometry_changed)
        for key in ("fine_size", "refine_depth"):
            self.inputs[key].editingFinished.connect(self.geometry_changed)
        self.generate_button = button(self, "Generate volume mesh", self.generate, primary=True)
        form.addRow(self.generate_button)
        self.quality_button = self._button(form, "Inspect active mesh quality", self.inspect_mesh_quality)
        self.step_note = Q.QLabel(
            "Mesh one selected watertight CAD body, up to 150,000 nodes / 75,000 elements. "
            "Generating a new mesh clears active supports and loads."
        )
        self.step_note.setWordWrap(True)
        form.addRow(self.step_note)
        section(form, "Other mesh sources")
        self._button(form, "Mesh a WHISPER wall", self.open_pressure_mesh)
        self._button(form, "Import mesh or surface…", lambda: self.show_setup_panel("Import and exchange"))
        self.toolbox.addItem(self.scroll_panel(mesh_panel), "2  Volume mesh")
        imports = Q.QWidget()
        imported_form = Q.QFormLayout(imports)
        section(imported_form, "Import and exchange")
        self._entry(imported_form, "Import file", "importfile", "")
        self._combo(
            imported_form, "Source units", "importunits", ["mm", "m", "cm", "in"]
        )
        self._button(
            imported_form, "Choose import file...", self.choose_import
        )
        self._button(imported_form, "Import / preview file", self.import_file)
        self._button(
            imported_form, "Mesh closed surface", self.mesh_imported_surface
        )
        self._button(imported_form, "Open saved import", self.open_import)
        self._combo(imported_form, "Imported node set", "nodeset", [])
        self.inputs["nodeset"].currentTextChanged.connect(self.inspect_node_set)
        self._button(imported_form, "Fix selected node set XYZ", self.fix_node_set)
        note = Q.QLabel(
            "FE meshes: INP, MSH, VTU. Surface preview: STL, OBJ, PLY, 3MF. "
            "SLDPRT/SLDASM conversion uses SolidWorks on Windows. Mesh one selected assembly body. "
            "Closed single surface shells can be volume meshed; inspect the result."
        )
        note.setWordWrap(True)
        imported_form.addRow(note)
        self.toolbox.addItem(self.scroll_panel(imports), "Import and exchange")
        ntop = Q.QWidget()
        ntop_form = Q.QFormLayout(ntop)
        section(ntop_form, "nTop Automate export")
        self._entry(
            ntop_form,
            "nTopCL executable",
            "ntopexe",
            os.environ.get("ANVIL_NTOP_EXECUTABLE", ""),
        )
        self._button(ntop_form, "Choose nTopCL...", self.choose_ntop_executable)
        self._entry(ntop_form, "Input JSON (optional)", "ntopjson", "")
        self._button(ntop_form, "Choose input JSON...", self.choose_ntop_inputs)
        self._entry(
            ntop_form, "Export Text input name", "ntopinput", "ANVIL export path"
        )
        self._entry(ntop_form, "Export filename", "ntopname", "export.inp")
        self._entry(ntop_form, "Timeout seconds", "ntoptimeout", "300")
        text = Q.QLabel(
            "Experimental: select a prepared .ntop in Import and exchange. "
            "Expose the export filename as this Text input and use an installed licensed nTop Automate. "
            "ANVIL runs a copy of the notebook and checks the exported file. "
            "Without JSON, only the export path is passed; other inputs use notebook defaults."
        )
        text.setWordWrap(True)
        ntop_form.addRow(text)
        self.toolbox.addItem(self.scroll_panel(ntop), "nTop Automate export")

        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        self.setup_form = form
        section(form, "Material")
        self._entry(form, "Young’s modulus [Pa]", "E", "7e10")
        self._entry(form, "Poisson ratio", "nu", "0.3")
        self.component_links = {}
        self.applied_component = None
        self.component_button = self._button(form, "Apply FOUNDRY component", self.apply_component)
        self.component_button.hide()
        self._button(form, "Save print card template…", self.save_print_template)
        self._button(form, "Compare print coupons…", self.print_coupons)
        self._button(form, "Solve with print card…", self.solve_printed)
        section(form, "Supports and loads")
        self.assignment_summary = ui_label("", "readout")
        form.addRow(self.assignment_summary)
        self._combo(form, "Selected face", "region", [])
        self.inputs["region"].currentTextChanged.connect(self.select_region)
        self.fix_button = self._button(form, "Fix selected face (XYZ)", self.fix_face)
        self._combo(
            form, "Surface load", "loadtype", ["Total vector force", "Inward pressure"]
        )
        for label, key, default in [
            ("Force X N", "fx", "0"),
            ("Force Y N", "fy", "0"),
            ("Force Z N", "fz", "-100"),
            ("Pressure Pa", "pressure", "0"),
        ]:
            self._entry(form, label, key, default)
        self.load_button = button(self, "Add load to selected face", self.add_load, primary=True)
        form.addRow(self.load_button)
        self._button(form, "Clear supports and loads", self.clear_assignments)
        section(form, "Other loads")
        actions(self, form, ("Loads and CFD", lambda: self.show_setup_panel("Loads and CFD")),
                ("WHISPER…", self.open_pressure_study))
        self.toolbox.addItem(
            self.scroll_panel(setup), "3  Material, supports and loads"
        )
        from .load_study_ui import LoadWorkspace
        self.loads_ui = LoadWorkspace(self, self.mesh_form)
        review = Q.QWidget()
        self.result_form = Q.QFormLayout(review)
        section(self.result_form, "Results")
        self.result_summary = ui_label("", "readout")
        self.result_form.addRow(self.result_summary)
        self._button(self.result_form, "Open checked run…", self.open_run)
        self.toolbox.addItem(self.scroll_panel(review), "5  Results")
        coupling = Q.QWidget()
        form = Q.QFormLayout(coupling)
        section(form, "Coupling foundation")
        self._entry(
            form,
            "preCICE Python",
            "precicepython",
            os.environ.get("ANVIL_PRECICE_PYTHON", sys.executable),
        )
        explanation = Q.QLabel(
            "Protocol reference only. Production FE/CFD participants are a later milestone."
        )
        explanation.setWordWrap(True)
        form.addRow(explanation)
        self._button(form, "Check coupling runtime", self.check_coupling)
        self._button(form, "Run two-participant reference", self.coupling_reference)
        self.toolbox.addItem(self.scroll_panel(coupling), "Coupling foundation")
        self.inspector = Q.QTextEdit()
        self.inspector.setReadOnly(True)
        self.inspector.setMaximumHeight(110)
        self.details_toggle = disclosure("Details", self.inspector)
        layout.addWidget(self.details_toggle)
        layout.addWidget(self.inspector)
        center = Q.QWidget()
        v = Q.QVBoxLayout(center)
        v.setContentsMargins(8, 4, 4, 4)
        v.setSpacing(5)
        splitter.addWidget(center)
        splitter.setSizes([400, 1080])
        splitter.setStretchFactor(1, 1)
        toolbar = Q.QHBoxLayout()
        v.addLayout(toolbar)
        self.field = Q.QComboBox()
        self.field.addItems(FIELDS)
        self.field.currentTextChanged.connect(self._change_surface_field)
        toolbar.addWidget(self.cad_view.source, 1)
        toolbar.addWidget(self.cad_view.style)
        toolbar.addWidget(self.field, 2)
        self.mode = Q.QComboBox()
        self.mode.addItems(
            [
                "Surface",
                "Clip X",
                "Clip Y",
                "Clip Z",
                "Section X",
                "Section Y",
                "Section Z",
            ]
        )
        self.mode.currentTextChanged.connect(lambda *_: self.redraw())
        toolbar.addWidget(self.mode)
        self.edges = Q.QCheckBox("Edges")
        self.edges.setChecked(True)
        self.edges.toggled.connect(lambda *_: self.redraw())
        toolbar.addWidget(self.edges)
        self.boundaries = Q.QCheckBox("Supports / loads")
        self.boundaries.setChecked(True)
        self.boundaries.toggled.connect(lambda *_: self.redraw())
        toolbar.addWidget(self.boundaries)
        self.undeformed = Q.QCheckBox("Undeformed outline")
        self.undeformed.toggled.connect(lambda *_: self.redraw())
        self.static_heading = section(self.result_form, "Static display")
        self.result_form.addRow(self.undeformed)
        self.cfd_pressure = Q.QCheckBox("CFD pressure")
        self.cfd_pressure.toggled.connect(lambda *_: self.redraw())
        self.result_form.addRow(self.cfd_pressure)
        self.view_space = Q.QWidget()
        toolbar.addWidget(self.view_space, 1)
        self.plotter = QtInteractor(center, auto_update=False, multi_samples=0)
        v.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#101010")
        self.plotter.add_axes()
        bottom = Q.QHBoxLayout()
        v.addLayout(bottom)
        bottom.setSpacing(4)
        self.deformation = Q.QDoubleSpinBox()
        self.deformation.setRange(0, 1e6)
        self.deformation.setDecimals(2)
        self.deformation.valueChanged.connect(lambda *_: self.redraw())
        self.result_form.addRow("Deformation scale", self.deformation)
        for text, slot in [
            ("Fit / iso", lambda: self.camera("iso")),
            ("X", lambda: self.camera("x")),
            ("Y", lambda: self.camera("y")),
            ("Z", lambda: self.camera("z")),
            ("Screenshot", self.screenshot),
        ]:
            if text == "Screenshot":
                bottom.addStretch(1)
            b = Q.QPushButton(text)
            b.clicked.connect(slot)
            bottom.addWidget(b)
        self.caption = Q.QLabel(
            "Left-click a named surface to select it. Mouse: rotate, pan, zoom. SI: m, N, Pa."
        )
        self.caption.setObjectName("viewCaption")
        self.caption.setWordWrap(True)
        v.addWidget(self.caption)
        self.statusBar().showMessage(
            "Create geometry or open a model. All solving uses the shared ANVIL services."
        )
        self.geometry_progress = GeometryProgress()
        self.statusBar().addPermanentWidget(self.geometry_progress)
        self.cancel_mesh_button = Q.QPushButton("Cancel active job")
        self.cancel_mesh_button.setEnabled(False)
        self.cancel_mesh_button.clicked.connect(self.cancel_mesh)
        self.statusBar().addPermanentWidget(self.cancel_mesh_button)
        from .workbench_navigation import menu_group
        menus = {name: self.menuBar().addMenu(name) for name in ("File", "Analysis", "Studies", "Results", "Exchange")}
        self.workflow_actions = []
        self.navigation_actions = []
        for text, slot in [
            ("Open model", self.open_model),
            ("Planar frictionless contact", self.open_contact_ui),
            ("Contact mesh and penalty studies", self.open_contact_study_ui),
            ("New structural project from active solid", self.new_structural_project_ui),
            ("Edit / solve structural project", self.edit_structural_project_ui),
            ("Review checked structural project", self.open_structural_project_ui),
            ("Open checked run", self.open_run),
            ("Run modal mesh study request", self.run_modal_study_ui),
            ("Review checked modal mesh study", self.open_modal_study_ui),
            ("Review modal participation and mass", self.open_modal_mass_ui),
            ("Run prestressed modal request", self.run_prestressed_request_ui),
            ("Run modes from checked elastic preload", self.run_prestressed_from_archive_ui),
            ("Review checked prestressed modal run", self.open_prestressed_ui),
            ("Run 3D steady thermal request", self.run_thermal_solid_ui),
            ("Transient thermal histories", self.open_transient_thermal_ui),
            ("Harmonic archive review", self.open_harmonic_review_ui),
            ("Forced structural histories", self.open_forced_dynamics_ui),
            ("Force history from current solid", self.force_current_solid_ui),
            ("Forced-response mode-count studies", self.open_forced_mode_study_ui),
            ("Forced-response time-resolution studies", self.open_forced_time_study_ui),
            ("Thermal timestep studies", self.open_thermal_timestep_ui),
            ("Review checked 3D thermal results", self.open_thermal_solid_ui),
            ("Run sequential 3D thermoelastic request", self.run_thermoelastic_ui),
            ("Review checked 3D thermoelastic results", self.open_thermoelastic_ui),
            ("Run bonded assembly request", self.run_assembly_ui),
            ("Review checked bonded assembly", self.open_assembly_ui),
            ("Review checked nonlinear archive", self.open_nonlinear_review),
            ("Run nonlinear sensitivity request", self.run_nonlinear_study_ui),
            ("Review checked nonlinear sensitivity study", self.open_nonlinear_study_ui),
            ("Save model", self.save_model),
            ("Export CalculiX input", self.export_input),
            ("Tension benchmark setup", self.tension_setup),
            ("Three-mesh cantilever study", self.study),
            ("Export CSV", self.csv),
            ("Export VTU", self.vtu),
        ]:
            group = menu_group(text)
            action = menus[group].addAction(text)
            action.triggered.connect(slot)
            self.workflow_actions.append((group, action))
        action = menus["Exchange"].addAction("Review WHISPER exported run")
        action.triggered.connect(self.open_whisper_exchange)
        self.workflow_actions.append(("Exchange", action))
        action = menus["Exchange"].addAction("VALINOR project copies…")
        action.triggered.connect(self.open_valinor)
        self.workflow_actions.append(("Exchange", action))
        action = menus["Exchange"].addAction("CFD pressure load case / results")
        action.triggered.connect(self.open_pressure_study)
        self.workflow_actions.append(("Exchange", action))
        action = menus["Exchange"].addAction("Prepare solid from CFD wall")
        action.triggered.connect(self.open_pressure_mesh)
        self.workflow_actions.append(("Exchange", action))
        action = menus["Exchange"].addAction("Compare CFD pressure cases")
        action.triggered.connect(self.open_pressure_comparison)
        self.workflow_actions.append(("Exchange", action))
        from .analysis_tool_dialogs import install_tools
        install_tools(self, menus)
        for title, panel in [("Preview geometry", "Geometry"),
                             ("Prepare volume mesh", "Volume mesh"),
                             ("Import mesh or surface", "Import and exchange"),
                             ("nTop Automate export", "nTop Automate export"),
                             ("Loads and CFD", "Loads and CFD"),
                             ("View results and exports", "5  Results"),
                             ("Assign material, supports and loads", "Material, supports and loads"),
                             ("Choose static, modal or buckling analysis", "Analysis and mode shapes"),
                             ("Configure nonlinear static analysis", "Nonlinear"),
                             ("Inspect coupling runtime", "Coupling foundation")]:
            action = QtGui.QAction(title, self)
            action.triggered.connect(lambda checked=False, name=panel: self.show_setup_panel(name))
            self.workflow_actions.append(("Setup", action))
        self.plotter.enable_surface_point_picking(
            callback=self.picked,
            use_picker=True,
            picker="cell",
            show_point=False,
            show_message=False,
            left_clicking=True,
        )

    def _entry(self, form, label, key, value):
        w = Q.QLineEdit(value)
        w.setAccessibleName(label)
        self.inputs[key] = w
        form.addRow(label, w)
        self.controls.append(w)

    def _combo(self, form, label, key, choices):
        w = Q.QComboBox()
        w.addItems(choices)
        w.setSizeAdjustPolicy(Q.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(7)
        w.setAccessibleName(label)
        self.inputs[key] = w
        form.addRow(label, w)
        self.controls.append(w)

    def _button(self, form, text, slot):
        b = button(self, text, slot)
        form.addRow(b)
        return b

    def value(self, key):
        w = self.inputs[key]
        return w.currentText() if isinstance(w, Q.QComboBox) else w.text()

    def scroll_panel(self, widget):
        form = widget.layout()
        if isinstance(form, Q.QFormLayout):
            form.setContentsMargins(4, 2, 6, 6)
            form.setVerticalSpacing(6)
            form.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
            form.setRowWrapPolicy(Q.QFormLayout.WrapLongRows)
        scroll = Q.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        return scroll

    def geometry_changed(self, *changes):
        self._pending_preset = None
        self.geometry_dirty = True
        if (self.value("shape") not in {"step", "iges", "brep"} or
                self.cad_binding != (self.value("step"), self.value("units"), self.heal_cad.isChecked())):
            if self.cad_view.active:
                self.caption.setText("CAD settings changed. Inspect the CAD again to refresh the preview.")
            self.cad_view.clear()
        elif self.cad_view.surfaces and not self.cad_view.matches(self.mesh):
            self.cad_view.style.setCurrentIndex(0)
        self.invalidate_results()
        self.statusBar().showMessage(
            "Geometry settings changed. Generate a new mesh before solving."
        )
        # Both SKYFALL handoffs explicitly notify us after installing the STEP
        # and clearing the CAD binding. Never launch a job on each editor signal.
        if (self._hosted and not changes and self.sender() is None
                and self.cad_binding is None and self.value("shape") == "step"
                and self.value("step")):
            with QtCore.QSignalBlocker(self.inputs["body"]):
                self.inputs["body"].clear()
                self.inputs["body"].addItem("Automatic: one solid")
            self.cad_view.schedule()

    def material_changed(self, *_):
        self.invalidate_results()
        self.statusBar().showMessage(
            "Material edited. Solve again to compute updated results."
        )

    def invalidate_results(self):
        self.loads_ui.reset()
        self.invalidate_eigen()
        self.loaded = None
        self.inspector.clear()
        self.refresh_tree()
        self.redraw()

    def error(self, exc):
        self.statusBar().showMessage(str(exc))
        Q.QMessageBox.critical(self, "ANVIL", str(exc))

    def geometry_request(self):
        return SolidGeometry(
            shape=self.value("shape"),
            length_m=float(self.value("length")),
            width_m=float(self.value("width")),
            height_m=float(self.value("height")),
            radius_m=float(self.value("radius")),
            mesh_size_m=float(self.value("size")),
            step_units=self.value("units"),
            cad_mesh_profile={"Curved CAD": "standard", "Thin features": "thin_features"}[self.value("cad_mesh_profile")],
        )

    def open_printed(self, path=None):
        from .printed_cad import read_printed, mesh_request
        if self.busy:
            return
        if not path:
            path, _ = Q.QFileDialog.getOpenFileName(self, "Open HELIX print kit", "", "Print kit (printed.json)")
        if not path:
            return
        try:
            path = Path(path)
            rows = read_printed(path)
            name = next(iter(rows))
            if len(rows) > 1:
                name, ok = Q.QInputDialog.getItem(self, "Printed CAD", "Component", list(rows), 0, False)
                if not ok:
                    return
            row = rows[name]
            request = mesh_request(row)
            source = str(path.parent/row["file"])
            self.inputs["shape"].setCurrentText("step")
            self.inputs["step"].setText(source)
            self.inputs["units"].setCurrentText("mm")
            self.inputs["cad_mesh_profile"].setCurrentText("Thin features")
            self.inputs["size"].setText(f"{request.mesh_size_m:.9g}")
            self.heal_cad.setChecked(False)
            self.inputs["body"].clear()
            self.inputs["body"].addItem("Automatic: one solid")
            self.cad_binding = self.cad_sha = None
            self.print_source = (source, row)
            self.inputs["E"].clear()
            self.inputs["nu"].clear()
            self.geometry_changed()
            if not self._hosted:
                self.inspect_cad()
        except Exception as exc:
            self.error(exc)

    def printed_row(self):
        source = getattr(self, "print_source", None)
        if source and self.value("shape") == "step" and self.value("step") == source[0]:
            return source[1]
        return None

    def verified_print(self):
        from .printed_cad import read_printed
        row = self.printed_row()
        if row is None:
            raise ValueError("Open a HELIX printed CAD kit first.")
        current = read_printed(Path(self.value("step")).parent/"printed.json").get(row["name"])
        if current != row:
            raise ValueError("The print kit has changed. Reopen it and mesh again.")
        return current

    def save_print_template(self):
        from .print_strength import card_template
        try:
            template = card_template(self.verified_print())
            path, _ = Q.QFileDialog.getSaveFileName(
                self, "Save blank material card", "print-card.json", "JSON (*.json)")
            if path:
                with Path(path).open("x", encoding="utf-8") as stream:
                    json.dump(template, stream, indent=2)
                self.inspector.setPlainText(
                    "Fill all fields with reviewed deposited-material data in MPa.\n"
                    "Normal order 1, 2, 3. Pair order 12, 13, 23. Axis 3 is build Z.\n"
                    "Axis 1 angle is counterclockwise from bed X in degrees.\n"
                    "For sliced paths, set direction_mode to roads and axis1_deg to the offset from each line.\n"
                    "Assign supports and loads, then use Solve with print card.")
        except Exception as exc:
            self.error(exc)

    def print_coupons(self):
        from .print_strength import read_card
        from .print_coupons import compare, template
        try:
            row = self.verified_print()
            path, _ = Q.QFileDialog.getOpenFileName(self, "Select print card", "", "JSON (*.json)")
            if not path:
                return
            card = read_card(path)
            if row["sha256"] != card.step_sha256:
                raise ValueError("Select a card matching this printed part.")
            answer = Q.QMessageBox.question(self, "Coupon records",
                "Create a blank coupon record? Choose No to compare existing readings.",
                Q.QMessageBox.Yes | Q.QMessageBox.No | Q.QMessageBox.Cancel)
            if answer == Q.QMessageBox.Yes:
                path, _ = Q.QFileDialog.getSaveFileName(self, "New record", "coupons.json", "JSON (*.json)")
                if path:
                    with Path(path).open("x", encoding="utf-8") as stream:
                        json.dump(template(card), stream, indent=2)
                return
            if answer != Q.QMessageBox.No:
                return
            path, _ = Q.QFileDialog.getOpenFileName(self, "Coupon measurements", "", "JSON (*.json)")
            if not path:
                return
            report = compare(card, path)
            dialog = Q.QMessageBox(self)
            dialog.setWindowTitle("Printed material comparison")
            dialog.setTextFormat(QtCore.Qt.PlainText)
            lines = [f"{len(report['properties'])}/18 directional properties measured"]
            for item in report["properties"]:
                flag = " · limit exceeds sample minimum" if item["above_sample_minimum"] else ""
                lines.append(f"{item['property']} {item['axis']} · card {item['card']:.4g} · "
                             f"mean {item['mean']:.4g} (n={item['count']}){flag}")
            dialog.setText("\n".join(lines+[report["scope"]]))
            dialog.setDetailedText(json.dumps(report, indent=2))
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def solve_printed(self):
        from .print_strength import PrintRequest, read_card
        if self.busy:
            return
        try:
            if self.value("analysis") != "Static" or self.geometry_dirty or self.surface_preview is not None:
                raise ValueError("Use Static with a current printed solid mesh.")
            row = self.verified_print()
            if self.case is None or self.mesh is None or self.case.mesh != self.mesh:
                raise ValueError("Assign supports and loads on this mesh first.")
            path, _ = Q.QFileDialog.getOpenFileName(
                self, "Directional stiffness and strength card", "", "JSON (*.json)")
            if not path:
                return
            request = PrintRequest(base=self.case.model_copy(deep=True), part=row, card=read_card(path))
            self.invalidate_results()
            self.start_job("print-static", request, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def choose_step(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Choose CAD geometry", "", "CAD (*.step *.stp *.iges *.igs *.brep)"
        )
        if path:
            self.inputs["step"].setText(path)
            from .cad_import import CAD_SUFFIXES

            self.inputs["shape"].setCurrentText(CAD_SUFFIXES[Path(path).suffix.lower()])
            self.inputs["body"].clear()
            self.inputs["body"].addItem("Automatic: one solid")
            self.cad_binding = self.cad_sha = None
            self.geometry_changed()
            self.inspect_cad()

    def choose_executable(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, "CalculiX 2.23 executable")
        if path:
            self.inputs["executable"].setText(path)

    def load_vulcan_preset(self, *, initial=False):
        if self.busy:
            return
        if not initial and Q.QMessageBox.question(
            self, "Load Vulcan preset", "Replace the current geometry, mesh and assignments with Vulcan?"
        ) != Q.QMessageBox.Yes:
            return
        try:
            from tempfile import TemporaryDirectory
            from .aircraft_presets import write_vulcan
            if self._preset_directory is None:
                self._preset_directory = TemporaryDirectory(prefix="anvil-vulcan-")
            path = write_vulcan(self._preset_directory.name)
            for key, value in (("step", str(path)), ("shape", "step"), ("units", "mm"),
                               ("cad_mesh_profile", "Thin features")):
                widget = self.inputs[key]
                widget.blockSignals(True)
                try:
                    widget.setCurrentText(value) if isinstance(widget, Q.QComboBox) else widget.setText(value)
                finally:
                    widget.blockSignals(False)
            self.inputs['body'].blockSignals(True)
            self.inputs['body'].clear()
            self.inputs['body'].addItem('Automatic: one solid')
            self.inputs['body'].blockSignals(False)
            self.cad_binding = self.cad_sha = None
            self.mesh = self.case = self.loaded = self.mesh_folder = None
            self._display_surface = None
            self.surface_preview = self.selected_region = None
            self.geometry_dirty = True
            self.heal_cad.setChecked(False)
            if initial or not self.isVisible():
                self._pending_preset = str(path)
            else:
                self.preview_geometry()
        except Exception as exc:
            self.error(exc)

    def preview_geometry(self):
        self._pending_preset = None
        self.cad_view.clear()
        self.loads_ui.reset(mesh=True)
        self.invalidate_eigen()
        try:
            if self.value("shape") in {"step", "iges", "brep"}:
                from .aircraft_presets import is_vulcan, vulcan_preview
                if self.mesh is None:
                    self.plotter.clear_plane_widgets()
                    self.plotter.clear()
                    self.tree.clear()
                    if is_vulcan(self.value('step')):
                        preview = vulcan_preview()
                        points, lines = [], []
                        for curve in preview['curves']:
                            vertices = curve['points_m']
                            ids = list(range(len(points), len(points) + len(vertices)))
                            points.extend(vertices)
                            if curve['closed']:
                                ids.append(ids[0])
                            lines.extend([len(ids), *ids])
                        geometry = pv.PolyData(np.asarray(points), lines=np.asarray(lines))
                        self.plotter.add_mesh(geometry, color='#82d4d0', line_width=1.5, name='vulcan-preview')
                        Q.QTreeWidgetItem(self.tree, ['Vulcan Rev 001', 'CAD preset'])
                        self.camera('iso')
                        self.caption.setText('Vulcan aircraft geometry preview. Generate a volume mesh before assigning supports and loads.')
                        self.statusBar().showMessage('Vulcan CAD loaded; no structural mesh or solution has been computed.')
                        return
                if self.value("step"):
                    self.cad_view.schedule()
                else:
                    self.caption.setText("Choose a CAD file to preview its surfaces.")
                return
            r = self.geometry_request()
            self.plotter.clear_plane_widgets()
            self.plotter.clear()
            self.surface_preview = None
            self.mesh = None
            self._display_surface = None
            self.case = None
            self.loaded = None
            self.selected_region = None
            self.tree.clear()
            geom = (
                pv.Box(bounds=(0, r.length_m, 0, r.width_m, 0, r.height_m))
                if r.shape == "box"
                else pv.Cylinder(
                    center=(r.length_m / 2, 0, 0),
                    direction=(1, 0, 0),
                    radius=r.radius_m,
                    height=r.length_m,
                )
            )
            self.plotter.add_mesh(
                geom, color="#77c7d0", show_edges=self.edges.isChecked()
            )
            self.camera("iso")
            self.caption.setText(
                "Geometry preview. Generate a C3D10 volume mesh before assigning faces."
            )
            self.statusBar().showMessage(
                "Primitive preview; no FE solution has been computed."
            )
        except Exception as exc:
            self.error(exc)

    def start_job(self, action, request, **options):
        if self.busy:
            return
        self.cad_view.timer.stop()
        if action in {"mesh", "cad-inspect"}:
            options["progress_path"] = self.geometry_progress.begin(
                action, self.value("shape") in {"step", "iges", "brep"})
        self.menuBar().setEnabled(False)
        self.busy = True
        self.job_started = time.monotonic()
        self.job_action = action
        self.job_timeout = getattr(request, "timeout_s", options.get("timeout_s", 120))
        self.mesh_cancel = (
            threading.Event()
            if action in {"mesh", "cad-inspect", "import", "print-static", "solve", "eigen", "modal-study", "structural-project", "prestressed-modal", "nonlinear", "nonlinear-study", "assembly", "assembly-bar", "thermal-solid", "thermal-bar", "thermoelastic"}
            else None
        )
        if self.mesh_cancel is not None:
            options["cancel_event"] = self.mesh_cancel
        self.cancel_mesh_button.setEnabled(self.mesh_cancel is not None)
        self.refresh_workflow()
        messages = self.messages
        root = Path("runs").resolve()
        pure = request.model_copy(deep=True)
        for w in self.controls:
            w.setEnabled(False)
        self.statusBar().showMessage(
            "Running " + action + "; native time and output limits apply."
        )
        start_background(lambda: solid_worker(messages, action, pure, root, options))
        callback = getattr(self, '_skyfall_analysis_event', None)
        if callback and action in {'solve', 'eigen', 'nonlinear'}:
            callback('started', kind=action)

    def cancel_mesh(self):
        if self.busy and self.mesh_cancel is not None:
            self.mesh_cancel.set()
            self.cancel_mesh_button.setEnabled(False)
            self.statusBar().showMessage("Cancelling job; preserving diagnostics...")

    def generate(self):
        try:
            from .mesh_refinement import RefinedBoxGeometry
            recipe=self.geometry_request()
            if self.value("refine_region") != "Off":
                if recipe.shape != "box":
                    raise ValueError("Local face refinement requires a generated box.")
                recipe=RefinedBoxGeometry.model_validate(dict(recipe.model_dump(), region=self.value("refine_region"), fine_size_m=float(self.value("fine_size")), transition_m=float(self.value("refine_depth"))))
            self.start_job("mesh", recipe, **self.cad_options())
        except Exception as exc:
            self.error(exc)

    def inspect_mesh_quality(self):
        try:
            if self.mesh is None:raise ValueError("Generate or open a volume mesh first.")
            from .mesh_quality_ui import MeshQualityDialog
            from .mesh_refinement import read_refined_mesh
            archive = self.mesh_folder if self.mesh_folder and (Path(self.mesh_folder)/"quality.json").is_file() else None
            evidence=None
            if archive:
                mesh,evidence=read_refined_mesh(archive)
                if mesh != self.mesh:raise ValueError("Mesh changed since it was loaded.")
            MeshQualityDialog(self.mesh,self,archive=archive,evidence=evidence).exec()
        except Exception as exc:self.error(exc)

    def set_mesh(self, mesh, folder=None):
        self._pending_preset = None
        self.loads_ui.reset(mesh=True)
        self.cad_view.show_mesh(mesh)
        self.invalidate_eigen()
        self.geometry_dirty = False
        self.surface_preview = None
        self.mesh = mesh
        self._display_surface = None
        self.mesh_folder = folder
        self.case = None
        self.set_component_links(self.component_links)
        self.loaded = None
        self.selected_region = None
        combo = self.inputs["region"]
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(list(mesh.face_regions))
        combo.blockSignals(False)
        self.selected_region = combo.currentText() or None
        nodes = self.inputs["nodeset"]
        nodes.blockSignals(True)
        nodes.clear()
        nodes.addItems(list(self.node_sets()))
        nodes.blockSignals(False)
        self.refresh_tree()
        self.redraw(reset_camera=True)

    def refresh_tree(self):
        self.tree.clear()
        if self.mesh is None:
            return
        body = Q.QTreeWidgetItem(
            self.tree,
            [
                "Solid body",
                f"{len(self.mesh.nodes)} nodes / {len(self.mesh.tetrahedra)} C3D10",
            ],
        )
        group = Q.QTreeWidgetItem(body, ["Faces", str(len(self.mesh.face_regions))])
        for name, faces in self.mesh.face_regions.items():
            item = Q.QTreeWidgetItem(group, [name, f"{len(faces)} facets"])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, name)
        sets = self.node_sets()
        if sets:
            named = Q.QTreeWidgetItem(body, ["Imported node sets", str(len(sets))])
            for name, ids in sets.items():
                item = Q.QTreeWidgetItem(named, [name, f"{len(ids)} nodes"])
                item.setData(0, QtCore.Qt.ItemDataRole.UserRole, ["nodeset", name])
        if self.case:
            Q.QTreeWidgetItem(
                self.tree, ["Supports", f"{len(self.case.supports)} nodes"]
            )
            loads = Q.QTreeWidgetItem(
                self.tree,
                ["Loads", str(len(self.case.surface_loads) + len(self.case.forces))],
            )
            for load in self.case.surface_loads:
                Q.QTreeWidgetItem(
                    loads,
                    [
                        load.region,
                        (
                            f"{load.pressure_pa:g} Pa"
                            if load.pressure_pa
                            else str(load.total_force_n) + " N"
                        ),
                    ],
                )
        if self.loaded:
            Q.QTreeWidgetItem(self.tree, ["Results", "Physical checks passed"])
        self.tree.expandToDepth(0)

    def tree_selected(self, item, column):
        name = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if isinstance(name, (list, tuple)) and name[0] == "nodeset":
            self.inputs["nodeset"].setCurrentText(name[1])
            self.inspect_node_set()
        elif name:
            self.inputs["region"].setCurrentText(name)

    def select_region(self, name):
        if self.mesh is None or name not in self.mesh.face_regions:
            return
        self.selected_region = name
        self.inspector.setPlainText(
            f"{name}\n{len(self.mesh.face_regions[name])} exterior facets\n{len(self.mesh.region_nodes(name))} boundary nodes"
        )
        self.redraw()

    def picked(self, point, picker):
        if self.cad_view.active:
            self.cad_view.pick(picker)
            return
        if self.mesh is None or self.mode.currentText() != "Surface":
            return
        dataset = picker.GetDataSet()
        cell = picker.GetCellId()
        if dataset is None or cell < 0:
            return
        data = pv.wrap(dataset)
        if "solid_element_id" not in data.cell_data:
            return
        e = int(data.cell_data["solid_element_id"][cell])
        f = int(data.cell_data["solid_face_number"][cell])
        name = picked_region(self.mesh, e, f)
        if name:
            self.inputs["region"].setCurrentText(name)
        coords = np.asarray(self.mesh.nodes)
        shown = coords + (
            np.asarray(self.loaded["result"]["displacement_m"])
            * self.deformation.value()
            if self.loaded
            else 0
        )
        if self.eigen_loaded and data.n_points == len(coords):
            shown = np.asarray(data.points)
        i = int(np.linalg.norm(shown - np.asarray(point), axis=1).argmin())
        self.loads_ui.node.setText(str(i))
        text = f"Face: {name}\nElement {e}; native face {f}\nNearest input node {i}\nXYZ m: {coords[i]}"
        if self.loaded:
            r = self.loaded["result"]
            text += f'\nU m: {np.asarray(r["displacement_m"])[i]}\nNodal VM Pa: {r["nodal_von_mises_pa"][i]:.7g}'
        if self.eigen_loaded:
            mode = self.inputs["eigenmode"].currentData()
            vector = self.eigen_loaded["result"]["modes"][mode - 1]["shape_unit_peak"][
                i
            ]
            text += f"\nNormalized vector (dimensionless): {vector}"
        self.inspector.setPlainText(text)

    def set_component_links(self, links):
        from .component_materials import component_key
        self.component_links = links
        key = component_key(self.mesh)
        link = links.get(key)
        if self.applied_component is not None and self.applied_component != (key, link):
            # Do not carry a spar card onto a different body after remeshing.
            self.applied_component = None
            self._skyfall_static_material = self._skyfall_material_ref = self._skyfall_modal_density = None
            self.loads_ui.density.clear()
            for field in ("E", "nu", "density"):
                self.inputs[field].clear()
            if self.case is not None:
                self.invalidate_results()
        self.component_button.setVisible(bool(link))
        if link:
            self.component_button.setText(f"Apply FOUNDRY · {key}")
            self.component_button.setToolTip(link["name"])

    def apply_component(self):
        from .component_materials import component_key, material_for
        key = component_key(self.mesh)
        link = self.component_links.get(key)
        if not link or self.geometry_dirty or self.cad_view.active:
            self.statusBar().showMessage("Select a current component mesh with a matching FOUNDRY card.")
            return
        material = material_for(link)
        self.applied_component = (key, link)
        self._skyfall_static_material = material
        self._skyfall_material_ref = link["reference"]
        self._skyfall_modal_density = link["density"]
        self.inputs["E"].setText(str(link["E"]))
        self.inputs["nu"].setText(str(link["nu"]))
        self.inputs["density"].setText(str(link["density"]))
        self.loads_ui.density.setText(str(link["density"]))
        if self.case:
            self.case = self.case.model_copy(update={"material": material})
        self.material_changed()
        self.statusBar().showMessage(f"{key} · {link['name']}")

    def active_case(self, supports=None, loads=None):
        if self.surface_preview is not None:
            raise ValueError(
                "Surface preview is not a volume FE model. Open or generate a volume mesh first."
            )
        if self.mesh is None:
            raise ValueError("Generate or open a mesh first.")
        # Allow boundary assignments before supplying a card. No regular
        # solve or input export can use this material with blank fields.
        if (supports is not None or loads is not None) and self.printed_row() and not (
                self.value("E") or self.value("nu")):
            return SolidCase(mesh=self.mesh, supports=supports if supports is not None else
                             (self.case.supports if self.case else []),
                             surface_loads=loads if loads is not None else
                             (self.case.surface_loads if self.case else []),
                             forces=self.case.forces if self.case else [])
        if self.printed_row() and not (self.value("E") and self.value("nu")):
            raise ValueError("Use Solve with print card or enter both isotropic properties.")
        linked = getattr(self, '_skyfall_static_material', None)
        material_name = "Isotropic material"
        if self.case and (float(self.value("E")), float(self.value("nu"))) == (
                self.case.material.young_modulus_pa, self.case.material.poisson_ratio):
            material_name = self.case.material.name
        if linked is not None:
            density = getattr(self, '_skyfall_modal_density', None)
            density_matches = (density is None or self.value("analysis") != "Modal"
                               or float(self.value("density")) == density)
            if density_matches and (float(self.value("E")), float(self.value("nu"))) == (
                    linked.young_modulus_pa, linked.poisson_ratio):
                material_name = linked.name
            elif material_name == linked.name:
                material_name = "Edited isotropic material"
        return SolidCase(
            name=self.case.name if self.case else "3D solid model",
            mesh=self.mesh,
            material=Material(
                name=material_name,
                young_modulus_pa=float(self.value("E")),
                poisson_ratio=float(self.value("nu")),
            ),
            supports=(
                supports
                if supports is not None
                else (self.case.supports if self.case else [])
            ),
            surface_loads=(
                loads
                if loads is not None
                else (self.case.surface_loads if self.case else [])
            ),
            forces=self.case.forces if self.case else [],
        )

    def fixed(self, case):
        self.case = case
        self.invalidate_results()
        self.statusBar().showMessage(
            "Model updated. Solve to compute results for these assignments."
        )

    def fix_face(self):
        try:
            if not self.selected_region:
                raise ValueError("Select a named face.")
            previous = {s.node: s for s in self.case.supports} if self.case else {}
            for i in self.mesh.region_nodes(self.selected_region):
                previous[i] = SolidSupport(node=i)
            self.fixed(self.active_case(supports=list(previous.values())))
        except Exception as exc:
            self.error(exc)

    def add_load(self):
        try:
            if not self.selected_region:
                raise ValueError("Select a named face.")
            load = (
                SolidSurfaceLoad(
                    region=self.selected_region,
                    pressure_pa=float(self.value("pressure")),
                )
                if self.value("loadtype") == "Inward pressure"
                else SolidSurfaceLoad(
                    region=self.selected_region,
                    total_force_n=tuple(
                        float(self.value(k)) for k in ["fx", "fy", "fz"]
                    ),
                )
            )
            self.fixed(
                self.active_case(
                    loads=[*(self.case.surface_loads if self.case else []), load]
                )
            )
        except Exception as exc:
            self.error(exc)

    def clear_assignments(self):
        self.loads_ui.reset()
        self.invalidate_eigen()
        self.case = None
        self.loaded = None
        self.refresh_tree()
        self.redraw()
        self.statusBar().showMessage(
            "Assignments cleared. Select a face and add supports before solving."
        )

    def tension_setup(self):
        try:
            if self.mesh is None:
                raise ValueError("Generate or open a solid mesh first.")
            self.fixed(solid_preset(self.mesh, "tension", 1000.0))
            self.inputs["E"].setText("7e10")
            self.inputs["nu"].setText("0.3")
        except Exception as exc:
            self.error(exc)

    def solve(self):
        if self.value("analysis") == "Nonlinear static":
            return self.solve_nonlinear_ui()
        if self.value("analysis") != "Static":
            return self.solve_eigen_ui()
        try:
            if self.surface_preview is not None:
                raise ValueError(
                    "Surface preview has no FE volume mesh. Import a volume mesh or mesh CAD geometry first."
                )
            if self.geometry_dirty:
                raise ValueError(
                    "Geometry changed. Generate a new volume mesh before solving."
                )
            c = self.active_case()
            self.case = c
            self.loads_ui.reset()
            self.loaded = None
            self.redraw()
            self.start_job("solve", c, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def study(self):
        try:
            if self.value("refine_region") != "Off":
                raise ValueError("The uniform cantilever study requires local face refinement to be Off.")
            if self.surface_preview is not None or (
                self.mesh is not None and "imported_node_sets" in self.mesh.provenance
            ):
                raise ValueError(
                    "Automatic refinement studies require a CAD or primitive geometry recipe. An imported mesh needs separately generated refinement levels."
                )
            self.start_job(
                "study",
                self.geometry_request(),
                mode="cantilever",
                force_n=-100.0,
                **self.cad_options(),
                executable=self.value("executable") or None,
            )
        except Exception as exc:
            self.error(exc)

    def check_coupling(self):
        try:
            from .coupling import CouplingReference

            self.start_job(
                "coupling-runtime",
                CouplingReference(),
                python=self.value("precicepython"),
            )
        except Exception as exc:
            self.error(exc)

    def coupling_reference(self):
        try:
            from .coupling import CouplingReference

            self.start_job(
                "coupling", CouplingReference(), python=self.value("precicepython")
            )
        except Exception as exc:
            self.error(exc)

    def poll(self):
        if self.busy and self.mesh_cancel is not None and not self.mesh_cancel.is_set():
            if self.job_action in {"mesh", "cad-inspect"}:
                self.geometry_progress.refresh()
            elapsed = time.monotonic() - self.job_started
            self.statusBar().showMessage(
                f"{self.job_action}: {elapsed:.0f} s elapsed (per-process native limit {self.job_timeout:g} s). Cancellation is available."
            )
        try:
            action, path, value, error = self.messages.get_nowait()
        except queue.Empty:
            return
        if action in {"mesh", "cad-inspect"} and hasattr(self, "geometry_progress"):
            self.geometry_progress.hide()
        cancelled = self.mesh_cancel is not None and self.mesh_cancel.is_set()
        if action == 'mesh':
            self._skyfall_mesh_outcome = dict(success=not error and not cancelled, evidence=str(path))
        callback = getattr(self, '_skyfall_analysis_event', None)
        if callback and action in {'solve', 'eigen', 'nonlinear'}:
            callback('finished', success=not error and not cancelled, evidence=str(path),
                     detail=str(error or ('Cancelled' if cancelled else 'Native analysis completed.')))
        self.busy = False
        self.mesh_cancel = None
        self._workflow_state = None
        self.cancel_mesh_button.setEnabled(False)
        self.menuBar().setEnabled(True)
        for w in self.controls:
            w.setEnabled(True)
        if self._closing:
            self.close()
            return
        if action == "cad-inspect" and hasattr(self, "_inspection_source"):
            if cancelled or error:
                self.caption.setText("CAD preview cancelled." if cancelled else
                                     "CAD preview failed. Check the source and try Inspect CAD bodies again.")
            if error and self._auto_inspection:
                self.inspector.setPlainText(str(error))
                self.statusBar().showMessage("CAD preview unavailable. Open Details for the reason.")
                return
        if error:
            self.error(error)
            return
        if cancelled:
            self.statusBar().showMessage(
                f"Cancellation requested; completed archive retained at {path}. Open it explicitly to review."
            )
            return
        if action == "cad-inspect":
            if self._inspection_source != self.cad_source():
                self.statusBar().showMessage("CAD changed. Discarded the previous preview.")
                return
            self.show_cad_inspection(value)
        elif action == "import":
            if value["kind"] == "volume":
                self.set_mesh(value["value"], path)
                self.inspector.setPlainText(
                    "\n".join(self.mesh.provenance.get("warnings", []))
                    + "\nArchive: "
                    + str(path)
                )
                self.statusBar().showMessage(
                    "Volume mesh imported. Assign material, supports and loads before solving."
                )
            elif value["kind"] == "surface":
                self.inputs["importfile"].setText(value["source_file"])
                self.inputs["importunits"].setCurrentText(value["units"])
                self.show_surface(value["value"], path)
            else:
                from .cad_import import CAD_SUFFIXES

                source = value["cad_file"]
                self.inputs["step"].setText(source)
                self.inputs["shape"].setCurrentText(
                    CAD_SUFFIXES[Path(source).suffix.lower()]
                )
                self.inputs["units"].setCurrentText(self.value("importunits"))
                self.cad_binding = self.cad_sha = None
                self.inputs["body"].clear()
                self.inputs["body"].addItem("Automatic: one solid")
                self.geometry_changed()
                self.inspect_cad()
        elif action in {"coupling", "coupling-runtime"}:
            if action == "coupling-runtime":
                text = f"Core: {value.get('core_version')} / Python bindings: {value.get('bindings_version')}\nSocket prerequisites: {'available' if value.get('socket_transport_ready') else 'unavailable'}\n{value.get('socket_transport_error') or ''}\nDiagnostics: {path}"
            else:
                text = (
                    "Protocol reference passed\n"
                    + "\n".join(
                        f"{k}: {v:.6g}" for k, v in value.get("checks", {}).items()
                    )
                    + "\nDiagnostics: "
                    + str(path)
                )
            self.inspector.setPlainText(text)
            self.statusBar().showMessage(
                "Coupling runtime prerequisites available; run the protocol reference next"
                if value.get("socket_transport_ready")
                else (
                    "Protocol checks passed"
                    if value.get("passed")
                    else "Runtime loaded; socket transport unavailable. Inspect the readiness details."
                )
            )
        elif action == "thermoelastic":
            from .thermoelastic_review_ui import ThermoelasticReviewDialog

            ThermoelasticReviewDialog(value, self).exec()
        elif action in {"thermal-solid", "thermal-bar"}:
            from .thermal_solid_review_ui import ThermalSolidReviewDialog

            ThermalSolidReviewDialog(value, self).exec()
        elif action in {"assembly", "assembly-bar"}:
            from .assembly_review_ui import AssemblyReviewDialog

            AssemblyReviewDialog(value, self).exec()
        elif action == "eigen":
            self.load_eigen_review(value)
        elif action == "modal-study":
            from .modal_ui import ModalStudyDialog

            ModalStudyDialog(value, self).exec()
        elif action == "structural-project":
            from .structural_project_ui import StructuralProjectReview

            StructuralProjectReview(value, self).exec()
        elif action == "prestressed-modal":
            from .prestressed_ui import PrestressedModalDialog

            PrestressedModalDialog(value, self).exec()
        elif action == "nonlinear":
            self.show_nonlinear_review(value)
        elif action == "nonlinear-study":
            from .nonlinear_study_ui import NonlinearStudyDialog

            NonlinearStudyDialog(value, self).exec()
        elif action == "mesh":
            printed = self.printed_row()
            if printed:
                from .printed_cad import verify_mesh
                try:
                    from .print_measurements import observations
                    integrated = {}
                    measured = verify_mesh(value, printed, details=integrated)
                    readings = observations(Path(self.value("step")).parent, printed)
                except Exception as exc:
                    self.geometry_dirty = True
                    self.error(exc)
                    return
            self.set_mesh(value, path)
            if printed:
                density = str(printed["profile"]["density"])
                self.inputs["density"].setText(density)
                self.loads_ui.density.setText(density)
                self.inspector.setPlainText(
                    f'{printed["name"]} · mesh mass {measured*1000:.5g} g · CAD {printed["mass_kg"]*1000:.5g} g\n'
                    f'CG difference mm {np.round(integrated["cg_delta_mm"], 4)}\n'
                    "Assign supports and loads. Use Solve with print card for directional screening "
                    "or enter reference E and Poisson ratio for an isotropic solve.")
                if readings:
                    self.inspector.append(f"Scale mean {readings['mean_g']:.5g} g · n={readings['count']} · "
                                          f"CAD difference {readings['error_pct']:+.2f}%")
            if (getattr(self, '_skyfall_geometry_binding', None) and not cancelled
                    and self.value('shape') == 'step' and self.value('step') == getattr(self, '_skyfall_source_path', None)):
                self._skyfall_linked_mesh = value
            else:
                self._skyfall_linked_mesh = None
            self.statusBar().showMessage(
                "Mesh ready. Left-click faces or select them in the model tree."
            )
        elif action == "study":
            self.inspector.setPlainText(
                str(path)
                + "\n"
                + value["stop_reason"]
                + "\n"
                + "\n".join(
                    f'Level {v["level"]}: u={v["end_displacement_m"]:.7g} m; change={v["change_relative"]}'
                    for v in value["levels"]
                )
            )
            self.statusBar().showMessage(
                "Mesh study completed; tolerance is a mesh change, not an error bound."
            )
        else:
            self.load_review(value)
            if action == 'solve' and getattr(self, '_skyfall_geometry_binding', None):
                self._skyfall_linked_mesh = self.mesh

    def load_review(self, loaded):
        directional = loaded.get("report", {}).get("kind") == "printed_static_run"
        if directional:
            loaded = dict(loaded, case=loaded["case"].base, print_request=loaded["case"])
        self.inputs["analysis"].setCurrentText("Static")
        self.set_mesh(loaded["case"].mesh)
        self.case = loaded["case"]
        self.loaded = loaded
        # Whole-airframe face selection and dense mesh edges obscure contours.
        # Selection remains available explicitly through the tree or picking.
        self.selected_region = None
        self.inputs['region'].blockSignals(True)
        self.inputs['region'].setCurrentIndex(-1)
        self.inputs['region'].blockSignals(False)
        for control in (self.edges, self.boundaries):
            control.blockSignals(True); control.setChecked(False); control.blockSignals(False)
        self.inputs["E"].setText("" if directional else str(self.case.material.young_modulus_pa))
        self.inputs["nu"].setText("" if directional else str(self.case.material.poisson_ratio))
        self.field.blockSignals(True)
        for name in PRINT_FIELDS:
            index = self.field.findText(name)
            if index >= 0:
                self.field.removeItem(index)
        if directional:
            peaks = loaded["result"]["print_strength"]["element_peaks"]
            self.field.addItems([name for name, key in PRINT_FIELDS.items() if key in peaks])
        self.field.setCurrentText("Print utilization" if directional else "Nodal von Mises Pa")
        self.field.blockSignals(False)
        self.refresh_tree()
        self.redraw()
        r = loaded["result"]
        self.static_summary = (
            f"Max displacement    {np.linalg.norm(r['displacement_m'], axis=1).max():.5g} m\n"
            f"Peak von Mises    {np.max(r['ip_von_mises_pa']):.5g} Pa\n"
            "Unaveraged integration-point stress"
        )
        self.show_setup_panel("5  Results")
        self.inspector.setPlainText(
            str(loaded["directory"])
            + "\n\n"
            + "\n".join(f"{k}: {v:.6g}" for k, v in r["checks"].items())
        )
        if r.get('precision_diagnostics'):
            precision = r['precision_diagnostics']
            self.inspector.append('\nPrinted displacement verification\n'
                f"Raw strain discrepancy: {precision['kinematic_raw_relative']:.6g}\n"
                f"Propagated rounding bound: {precision['propagated_displacement_roundoff_relative']:.6g}\n"
                f"Excess beyond rounding: {precision['kinematic_excess_relative']:.6g}\n"
                'Values are relative to the strain scale; inspect thin-element resolution.')
        if directional:
            strength = r["print_strength"]
            status = "LIMIT EXCEEDED" if strength["limit_exceeded"] else "Screening only"
            self.inspector.append(f"\nDirectional print · {status}")
            self.inspector.append(loaded["print_request"].card.evidence)
            if "road_assignment" in strength:
                info = strength["road_assignment"]
                self.inspector.append(f"{info['orientation_groups']} road orientations · "
                                      f"{info['overlapping_centres']} centres at overlaps")
            for key in ("governing", "interlayer"):
                peak = strength[key]
                self.inspector.append(f"{key.title()} · {peak['mode']} · {peak['utilization']:.2%} "
                                      f"of limit · element {peak['element']}, point {peak['point']}")
            for mode, peak in strength["modes"].items():
                self.inspector.append(f"{mode}    {peak['demand_mpa']:.5g} / {peak['limit_mpa']:.5g} MPa")
            self.inspector.append(strength["scope"])
            self.statusBar().showMessage("Directional print · "+status+" · See integration-point checks")
        else:
            self.statusBar().showMessage(
                "Checked native result loaded. Nodal contours are extrapolated/averaged; Gauss peak is unaveraged."
            )

    def _change_surface_field(self, label):
        field = PRINT_FIELDS.get(label) or FIELDS.get(label)
        displayed = getattr(self, '_body_scalar', None)
        if not displayed or not field or not self.loaded:
            self.redraw()
            return
        actor, previous = displayed
        cached = getattr(self, '_display_surface', None)
        if cached is None:
            self.redraw()
            return
        mesh, result, scale, surface = cached
        if (mesh is not self.mesh or result is not self.loaded.get('result')
                or scale != self.deformation.value() or self.plotter.actors.get('body') is not actor
                or self.surface_preview is not None or self.mode.currentText() != 'Surface'
                or self.cfd_pressure.isChecked() or previous not in self.plotter.scalar_bars):
            self.redraw()
            return
        association = 'cell' if field in surface.cell_data else 'point'
        self.plotter.remove_scalar_bar(previous, render=False)
        actor.mapper.set_active_scalars(field, preference=association)
        actor.mapper.scalar_range = surface.get_data_range(field, preference=association)
        self.plotter.add_scalar_bar(title=field, mapper=actor.mapper, color='white', render=False)
        self._body_scalar = actor, field
        self._set_surface_caption(result, False)
        self.plotter.render()

    def redraw(self, reset_camera=False):
        if not self.isVisible():
            self._pending_mesh = self.mesh is not None
            return
        self._pending_mesh = False
        self._body_scalar = None
        if self.cad_view.active:
            self.cad_view.update_bodies()
            return
        if self.redraw_eigen(reset_camera):
            return
        if self.surface_preview is not None:
            return
        if self.mesh is None:
            return
        camera = self.plotter.camera_position
        self.plotter.clear_plane_widgets()
        self.plotter.clear()
        r = self.loaded["result"] if self.loaded else None
        scale = self.deformation.value() if r is not None else 0
        cached = getattr(self, '_display_surface', None)
        if cached is None or cached[0] is not self.mesh or cached[1] is not r:
            surface = surface_grid(self.mesh, r, scale)
        else:
            surface = cached[3]
            if cached[2] != scale:
                surface.points = np.asarray(self.mesh.nodes) + scale * np.asarray(r['displacement_m'])
        self._display_surface = self.mesh, r, scale, surface
        field = FIELDS.get(self.field.currentText()) if r else None
        if r and "print_strength" in r:
            field = PRINT_FIELDS.get(self.field.currentText(), field)
        pressure = self.loaded.get('pressure') if self.loaded else None
        self.cfd_pressure.setEnabled(pressure is not None)
        preview = self.loads_ui.preview if self.loads_ui.toggle.isChecked() else None
        pressure_mode = bool(preview or (pressure and self.cfd_pressure.isChecked()))
        if preview:
            pressure = preview
        self.field.setEnabled(not pressure_mode)
        self.mode.setEnabled(not pressure_mode)
        self.deformation.setEnabled(not pressure_mode)
        mode = self.mode.currentText()
        edges = self.edges.isChecked()
        if pressure_mode:
            pass  # Reference pressure replaces the filled structural contour.
        elif mode == "Surface":
            actor = self.plotter.add_mesh(
                surface,
                scalars=field,
                color="#78bfc9",
                show_edges=edges,
                cmap="turbo",
                name="body",
                scalar_bar_args={'color': 'white'},
            )
            if field:
                self._body_scalar = actor, field
            if self.selected_region:
                self.plotter.add_mesh(
                    region_surface(surface, self.mesh, self.selected_region),
                    color="#ffcf63",
                    opacity=0.4,
                    pickable=False,
                    name="selected",
                )
        else:
            from .solid_viewer import solid_grid

            grid = solid_grid(
                self.case if self.case else type("MeshView", (), {"mesh": self.mesh})(),
                r,
            )
            grid.points = surface.points.copy()
            axis = mode[-1].lower()
            if mode.startswith("Clip"):
                self.plotter.add_mesh_clip_plane(
                    grid, normal=axis, scalars=field, show_edges=edges, cmap="turbo", scalar_bar_args={'color': 'white'}
                )
            else:
                self.plotter.add_mesh(
                    surface, color="#7fa7b7", opacity=0.15, pickable=False
                )
                self.plotter.add_mesh_slice(
                    grid, normal=axis, scalars=field, cmap="turbo", scalar_bar_args={'color': 'white'}
                )
        if r and self.undeformed.isChecked():
            outline = surface_grid(self.mesh).extract_feature_edges(feature_angle=30,
                boundary_edges=True, non_manifold_edges=False, feature_edges=True, manifold_edges=False)
            if outline.n_cells:
                self.plotter.add_mesh(outline, color='#dddddd', line_width=1.5,
                                      opacity=.5, pickable=False, name='undeformed')
        if pressure_mode:
            from .pressure_workflow import pressure_grid
            self.plotter.add_mesh(pressure_grid(pressure), scalars='Gauge pressure Pa', cmap='coolwarm',
                                  pickable=False, name='cfd-pressure', scalar_bar_args={'color': 'white'})
        if self.case and self.boundaries.isChecked() and not preview:
            ids = sorted({s.node for s in self.case.supports})
            points = surface.points[ids]
            self.plotter.add_points(
                points,
                color="#7fe5ad",
                point_size=7,
                render_points_as_spheres=True,
                pickable=False,
            )
            from .solids import applied_forces

            loads = applied_forces(self.case)
            active = np.flatnonzero(
                np.linalg.norm(loads, axis=1)
                > np.linalg.norm(loads, axis=1).max(initial=0) * 1e-6
            )[:: max(1, len(loads) // 100)]
            span = np.ptp(surface.points, axis=0).max()
            if len(active):
                vec = loads[active]
                vec = vec / np.linalg.norm(vec, axis=1)[:, None]
                self.plotter.add_arrows(
                    surface.points[active],
                    vec,
                    mag=span * 0.06,
                    color="#ef8c7a",
                    pickable=False,
                )
        if reset_camera:
            self.camera("iso")
        else:
            self.plotter.camera_position = camera
            self.plotter.render()
        if preview:
            self.caption.setText("WHISPER pressure preview [Pa] on the reference surface. No loads applied.")
        else:
            self._set_surface_caption(r, pressure_mode)

    def _set_surface_caption(self, r, pressure_mode):
        self.caption.setText(
            (
                "Results: "
                + ('CFD gauge pressure [Pa]' if pressure_mode else self.field.currentText())
                + ". Nodal stress is extrapolated/averaged; Gauss peak is unaveraged. "
                if r
                else "Model setup. "
            )
            + (f"Actual max displacement: {np.linalg.norm(r['displacement_m'], axis=1).max():.6g} m. " if r else '')
            + ('CFD pressures use the undeformed reference coordinates. ' if pressure_mode
               else f'Display scale: {self.deformation.value():g}x. ' if r else '')
            + f'Selected face: {self.selected_region or "none"}. Left-click to select/probe. Deformation is visual only.'
        )

    def camera(self, axis):
        {
            "iso": self.plotter.view_isometric,
            "x": self.plotter.view_yz,
            "y": self.plotter.view_xz,
            "z": self.plotter.view_xy,
        }[axis]()
        self.plotter.reset_camera()
        if (self.cad_view.active and min(self.plotter.renderer.GetSize()) > 1
                and any(actor.visibility for actor in self.cad_view.actors.values())):
            self.plotter.renderer.ResetCameraScreenSpace(0.90)
            self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def cad_options(self):
        r = self.geometry_request()
        if r.shape not in {"step", "iges", "brep"}:
            return {}
        index = self.inputs["body"].currentIndex() - 1
        if index < 0 and self.cad_view.surfaces:
            if self.inputs["body"].count() == 1:
                raise ValueError("No closed solid found. Repair or re-export the CAD before meshing.")
            raise ValueError("Select one solid in the viewport or in Geometry before meshing.")
        binding = (self.value("step"), self.value("units"), self.heal_cad.isChecked())
        if index >= 0 and binding != self.cad_binding:
            raise ValueError("CAD options changed; inspect and select its body again.")
        printed = self.printed_row()
        if printed and (binding != self.cad_binding or self.cad_sha != printed["sha256"]
                        or binding[1:] != ("mm", False)):
            raise ValueError("Reopen the printed kit with mm units and healing disabled.")
        return {
            "cad_file": self.value("step") or None,
            "body_index": index if index >= 0 else None,
            "heal": self.heal_cad.isChecked(),
            "expected_cad_sha256": (
                self.cad_sha if binding == self.cad_binding else None
            ),
        }

    def cad_source(self):
        return self.value("step"), self.value("units"), self.heal_cad.isChecked(), self.value("shape")

    def inspect_cad(self, *, automatic=False):
        if self.busy:
            return
        try:
            if self.value("shape") not in {"step", "iges", "brep"}:
                raise ValueError("Choose STEP, IGES or BREP geometry first.")
            self._inspection_source = self.cad_source()
            self._auto_inspection = automatic
            self.cad_view.clear()
            self.plotter.clear_plane_widgets()
            self.plotter.clear()
            self.caption.setText("Reading CAD surfaces…")
            self.start_job(
                "cad-inspect",
                SolidGeometry(shape=self.value("shape"), step_units=self.value("units")),
                cad_file=self.value("step"),
                heal=self.heal_cad.isChecked(),
            )
        except Exception as exc:
            self.error(exc)

    def show_cad_inspection(self, info):
        self.cad_binding = (
            self.value("step"),
            self.value("units"),
            self.heal_cad.isChecked(),
        )
        self.cad_sha = info["source_sha256"]
        row = self.printed_row()
        if row and (row["sha256"] != self.cad_sha or info["body_count"] != 1):
            self.cad_sha = None
            self.error(ValueError("Printed STEP changed or contains multiple solids. Re-export the kit."))
            return
        self._path_datum = dict(file=self.value("step"), sha256=self.cad_sha,
                                channels=info.get("helix_channels", []))
        combo = self.inputs["body"]
        previous = combo.currentText()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Automatic: one solid" if info["body_count"] == 1 else
                      "Select a solid" if info["body_count"] else "No closed solid")
        for body in info["bodies"]:
            combo.addItem(
                f'Body {body["index"] + 1}: {body["name"]} ({body["volume_m3"]:.6g} m³)'
            )
        if info["body_count"] == 1:
            combo.setCurrentIndex(1)
        elif self._auto_inspection:
            # Legacy workspace snapshots used a zero-based prefix.
            prefix, _, label = previous.partition(": ")
            if prefix.isdecimal():
                previous = f"Body {int(prefix) + 1}: {label}"
            if combo.findText(previous) > 0:
                combo.setCurrentText(previous)
        combo.blockSignals(False)
        if self.mesh is not None and (
            self.mesh.provenance.get("cad_sha256") != self.cad_sha
            or self.mesh.provenance.get("selected_body_index") != combo.currentIndex() - 1
        ):
            self.geometry_dirty = True
            self.invalidate_results()
        lines = [
            f'CAD inspection: {info["body_count"]} solids, {info["surface_count"]} surfaces',
            "All displayed dimensions and volumes use meters.",
        ]
        if row:
            p = row["profile"]
            lines += [f'{row["name"]} · {row["mode"]} · {p["filament"]}',
                      f'{p["walls"]} walls · {p["infill"]}% {p["pattern"]} · {row["mass_kg"]*1000:.5g} g',
                      f'Aircraft CG (m) {row["cg_m"]}', "Verify mesh convergence and material data."]
        for body in info["bodies"]:
            lines.append(
                f'Body {body["index"] + 1}: {body["name"]}\n  Volume {body["volume_m3"]:.6g} m³; {body["faces"]} faces'
            )
        for channel in info.get("helix_channels", ()):
            stock = "spar installed" if channel["stock"] else "empty channel"
            lines.append(f'{channel["key"]} | channel diameter {2000*channel["radius_m"]:.4g} mm | {stock}')
        if info["healing"]["heal"]:
            lines.append(
                f'Sew/heal enabled: {info["body_count_before_healing"]} → {info["body_count"]} solids. Small features were retained.'
            )
        if not info["bodies"]:
            lines.append(
                "No closed solid found. For a closed surface shell, try Sew/heal; otherwise repair or re-export the CAD model."
            )
        lines.append(
            "Select one body for meshing. Original inputs and conversion details are saved in the inspection archive."
        )
        self.inspector.setPlainText("\n".join(lines))
        count = info["body_count"]
        self.statusBar().showMessage(
            "One solid selected. Open Volume mesh when ready." if count == 1 else
            f"{count} CAD solids found. Select one body for meshing." if count else
            "No closed solid found. Inspect the surface or repair the CAD before meshing."
        )
        self.cad_view.install(info)

    def choose_import(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self,
            "Choose interchange file",
            "",
            "Supported (*.inp *.msh *.vtu *.stl *.obj *.ply *.3mf *.sldprt *.sldasm *.ntop)",
        )
        if path:
            self.inputs["importfile"].setText(path)

    def import_file(self):
        try:
            from .interchange import InterchangeRequest

            source = self.value("importfile")
            suffix = Path(source).suffix.lower()
            if suffix in {".inp", ".msh", ".vtu"}:
                mode = "volume"
            elif suffix in {".stl", ".obj", ".ply", ".3mf"}:
                mode = "surface"
            elif suffix in {".sldprt", ".sldasm"}:
                mode = "solidworks"
            elif suffix == ".ntop":
                mode = "ntop"
            else:
                raise ValueError(
                    "Choose an FE mesh, surface file or SolidWorks part. Export nTop notebooks as STEP or FE INP."
                )
            self.start_job(
                "import",
                InterchangeRequest(
                    mode=mode,
                    source=source,
                    units=self.value("importunits"),
                    ntop_executable=self.value("ntopexe") or None,
                    ntop_input_json=self.value("ntopjson") or None,
                    ntop_export_input=self.value("ntopinput"),
                    ntop_export_name=self.value("ntopname"),
                    timeout_s=(
                        float(self.value("ntoptimeout")) if mode == "ntop" else 120
                    ),
                ),
            )
        except Exception as exc:
            self.error(exc)

    def choose_ntop_executable(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Choose licensed nTop Automate executable"
        )
        if path:
            self.inputs["ntopexe"].setText(path)

    def choose_ntop_inputs(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Choose nTop input JSON", "", "JSON (*.json)"
        )
        if path:
            self.inputs["ntopjson"].setText(path)

    def mesh_imported_surface(self):
        try:
            from .interchange import InterchangeRequest

            self.start_job(
                "import",
                InterchangeRequest(
                    mode="surface-volume",
                    source=self.value("importfile"),
                    units=self.value("importunits"),
                    mesh_size_m=float(self.value("size")),
                ),
            )
        except Exception as exc:
            self.error(exc)

    def show_surface(self, value, path):
        self.loads_ui.reset(mesh=True)
        self.cad_view.clear()
        self.invalidate_eigen()
        self.surface_preview = value
        self.geometry_dirty = True
        self.plotter.clear_plane_widgets()
        self.plotter.clear()
        faces = np.column_stack(
            (np.full(len(value["triangles"]), 3), value["triangles"])
        )
        self.plotter.add_mesh(
            pv.PolyData(value["vertices"], faces.ravel()),
            color="#82d4d0",
            show_edges=self.edges.isChecked(),
        )
        self.camera("iso")
        self.inspector.setPlainText(
            f'Surface preview only\nWatertight: {value["watertight"]}\nConsistent winding: {value["winding_consistent"]}\nComponents: {value["components"]}\nArchive: {path}'
        )
        self.caption.setText(
            "Surface inspection only; no volume FE mesh or solution. Prior analysis model is retained until a volume mesh/model is opened."
        )
        self.statusBar().showMessage(
            "Surface loaded for inspection. Use CAD or a tetrahedral FE mesh for solving."
        )

    def open_import(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "Open saved interchange archive"
        )
        if not path:
            return
        try:
            from .interchange import read_interchange

            loaded = read_interchange(path)
            if loaded["request"].mode in {"volume", "surface-volume"}:
                self.set_mesh(loaded["value"], path)
            else:
                self.inputs["importfile"].setText(
                    str(
                        loaded["directory"]
                        / ("source" + Path(loaded["request"].source).suffix.lower())
                    )
                )
                self.inputs["importunits"].setCurrentText(loaded["request"].units)
                self.show_surface(loaded["value"], path)
        except Exception as exc:
            self.error(exc)

    def node_sets(self):
        if self.mesh is None:
            return {}
        groups = self.mesh.provenance.get("imported_node_sets", {})
        if not isinstance(groups, dict) or len(groups) > 512:
            raise ValueError("Invalid imported node sets.")
        for name, ids in groups.items():
            if (
                not isinstance(name, str)
                or not isinstance(ids, list)
                or not ids
                or len(ids) > 30000
                or any(
                    type(i) is not int or not 0 <= i < len(self.mesh.nodes) for i in ids
                )
            ):
                raise ValueError("Invalid imported node set IDs.")
        return groups

    def inspect_node_set(self, *_):
        try:
            name = self.value("nodeset")
            ids = self.node_sets().get(name)
            if ids is None:
                return
            self.inspector.setPlainText(
                f"Node set: {name}\n{len(ids)} nodes. Fix XYZ applies to exactly these nodes. For promoted linear meshes, face sets include the new mid-edge nodes."
            )
            if self.surface_preview is None:
                self.redraw()
                self.plotter.add_points(
                    np.asarray(self.mesh.nodes)[ids],
                    color="#ffcf63",
                    point_size=8,
                    name="imported-node-set",
                    render_points_as_spheres=True,
                )
        except Exception as exc:
            self.error(exc)

    def fix_node_set(self):
        try:
            ids = self.node_sets().get(self.value("nodeset"))
            if ids is None:
                raise ValueError("Select an imported node set.")
            previous = {s.node: s for s in self.case.supports} if self.case else {}
            for i in ids:
                previous[i] = SolidSupport(node=i)
            self.fixed(self.active_case(supports=list(previous.values())))
        except Exception as exc:
            self.error(exc)

    def open_valinor(self):
        if self.busy:
            return
        from .valinor_ui import ProjectDialog

        def current():
            if self.busy or self.geometry_dirty or self.surface_preview is not None:
                raise ValueError("Open or generate a current structural mesh before copying a solid.")
            return self.solid_document()

        ProjectDialog(self, current=current if self.mesh is not None else None).exec()

    def solid_document(self):
        if self.value("analysis") == "Nonlinear static":
            return self.active_nonlinear()
        if self.value("analysis") != "Static":
            return self.active_eigen()
        return self.active_case()

    def display_static_model(self, case):
        self.inputs["analysis"].setCurrentText("Static")
        self.set_mesh(case.mesh)
        self.case = case
        self.inputs["E"].setText(str(case.material.young_modulus_pa))
        self.inputs["nu"].setText(str(case.material.poisson_ratio))
        self.refresh_tree()
        self.redraw()

    def open_model(self):
        if getattr(self, '_skyfall_project_action', None):
            return self._skyfall_project_action('open')
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Open ANVIL solid model", "", "ANVIL model (*.json)"
        )
        if not path:
            return
        try:
            raw = read_utf8_text(path)
            document = json.loads(raw)
            if not isinstance(document, dict):
                raise ValueError("Expected an ANVIL solid model JSON object.")
            if document.get("kind") == "solid_nonlinear":
                from .solid_nonlinear import SolidNonlinearRequest

                self.load_nonlinear_model(SolidNonlinearRequest.model_validate_json(raw))
                return
            if document.get("kind") == "solid_eigen":
                from .solid_eigen import SolidEigenRequest

                self.load_eigen_model(SolidEigenRequest.model_validate_json(raw))
                return
            self.display_static_model(SolidCase.model_validate_json(raw))
        except Exception as exc:
            self.error(exc)

    def save_model(self):
        if getattr(self, '_skyfall_project_action', None):
            return self._skyfall_project_action('save')
        try:
            c = self.solid_document()
            path, _ = Q.QFileDialog.getSaveFileName(
                self, "Save model", "solid-model.json", "ANVIL model (*.json)"
            )
            if path:
                write_json_record(c, path, overwrite=True)
        except Exception as exc:
            self.error(exc)

    def run_thermoelastic_ui(self):
        if self.busy:
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, "Run prepared thermoelastic request", "", "ANVIL request (*.json)")
        if not path:
            return
        source = Q.QFileDialog.getExistingDirectory(self, "Select the request's checked thermal source archive")
        if not source:
            return
        try:
            from .thermoelastic_solids import ThermoelasticCase

            request = ThermoelasticCase.model_validate_json(read_utf8_text(path))
            self.start_job("thermoelastic", request, thermal_directory=source, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def open_thermoelastic_ui(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked 3D thermoelastic results")
        if not path:
            return
        try:
            from .thermoelastic_review import ThermoelasticReview
            from .thermoelastic_review_ui import ThermoelasticReviewDialog

            ThermoelasticReviewDialog(ThermoelasticReview(path), self).exec()
        except Exception as exc:
            self.error(exc)

    def run_thermal_solid_ui(self):
        if self.busy:
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, "Run thermal bar or prepared 3D thermal request", "", "ANVIL request (*.json)")
        if not path:
            return
        try:
            import os
            from .thermal_solids import SolidThermalCase
            from .thermal_solid_meshing import ThermalBarRequest

            data = json.loads(read_utf8_text(path))
            is_bar = data.get("kind") == "thermal_bar"
            request = (ThermalBarRequest if is_bar else SolidThermalCase).model_validate(data)
            executable = getattr(self, "thermal_executable", None) or os.environ.get("ANVIL_ELMER_EXECUTABLE")
            if not executable:
                executable, _ = Q.QFileDialog.getOpenFileName(self, "Choose ElmerSolver 26.2 executable")
                if not executable:
                    return
            self.thermal_executable = executable
            self.start_job("thermal-bar" if is_bar else "thermal-solid", request, executable=executable)
        except Exception as exc:
            self.error(exc)

    def open_thermal_solid_ui(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked 3D thermal results")
        if not path:
            return
        try:
            from .thermal_solid_review import ThermalSolidReview
            from .thermal_solid_review_ui import ThermalSolidReviewDialog

            ThermalSolidReviewDialog(ThermalSolidReview(path), self).exec()
        except Exception as exc:
            self.error(exc)

    def run_assembly_ui(self):
        if self.busy:
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, "Run bonded bar or prepared assembly request", "", "ANVIL request (*.json)")
        if not path:
            return
        try:
            from .assemblies import BondedAssemblyCase
            from .assembly_meshing import BondedBarRequest

            data = json.loads(read_utf8_text(path))
            is_bar = data.get("kind") == "bonded_bar"
            request = (BondedBarRequest if is_bar else BondedAssemblyCase).model_validate(data)
            if self.component_links and not is_bar:
                from .component_materials import assign_assembly
                request = assign_assembly(request, self.component_links)
                summary = "\n".join(f"{key}  ·  {link['name']}" for key, link in self.component_links.items())
                if Q.QMessageBox.question(self, "Confirm FOUNDRY assignments",
                        "Replace material on these bonded bodies? Other bodies keep their request values.\n" + summary,
                        Q.QMessageBox.Yes | Q.QMessageBox.No, Q.QMessageBox.No) != Q.QMessageBox.Yes:
                    return
            self.start_job("assembly-bar" if is_bar else "assembly", request, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def open_assembly_ui(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked bonded assembly")
        if not path:
            return
        try:
            from .assembly_review import AssemblyReview
            from .assembly_review_ui import AssemblyReviewDialog

            AssemblyReviewDialog(AssemblyReview(path), self).exec()
        except Exception as exc:
            self.error(exc)

    def run_nonlinear_study_ui(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Run prepared nonlinear study (independent of active model)", "", "ANVIL study (*.json)")
        if not path:
            return
        try:
            from .nonlinear_studies import NonlinearStudyRequest

            request = NonlinearStudyRequest.model_validate_json(read_utf8_text(path))
            self.start_job("nonlinear-study", request, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def open_nonlinear_study_ui(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked nonlinear sensitivity study")
        if not path:
            return
        try:
            from .nonlinear_study_archives import read_nonlinear_study
            from .nonlinear_study_ui import NonlinearStudyDialog

            NonlinearStudyDialog(read_nonlinear_study(path), self).exec()
        except Exception as exc:
            self.error(exc)

    def open_nonlinear_review(self):
        # Keep archive inspection separate from the active editable model.
        from .nonlinear_review_ui import open_nonlinear_review

        open_nonlinear_review(self)

    def open_run(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked solid run")
        if not path:
            return
        try:
            from .beam_archives import _bytes, _json
            from .solid_archives import read_solid_run

            # Use the largest supported manifest limit for dispatch; each reader
            # still validates its own size, schema and payload before display.
            kind = _json(_bytes(Path(path) / "run.json", 512 * 1024), "run.json").get("kind")
            if kind == "structural_project_run":
                from .structural_project_runs import read_structural_project_run
                from .structural_project_ui import StructuralProjectReview

                StructuralProjectReview(read_structural_project_run(path), self).exec()
            elif kind == "printed_static_run":
                from .print_strength import reopen
                self.load_review(reopen(path))
            elif kind == "solid_nonlinear_run":
                from .nonlinear_review import NonlinearReview

                self.show_nonlinear_review(NonlinearReview(path))
            elif kind in ("solid_eigen_run", "prestressed_modal_run"):
                from .eigen_archives import read_eigen_run

                self.load_eigen_review(read_eigen_run(path))
            else:
                loaded = read_solid_run(path)
                self.inputs["analysis"].setCurrentText("Static")
                self.load_review(loaded)
        except Exception as exc:
            self.error(exc)

    def export_input(self):
        try:
            if self.loaded and self.loaded.get("print_request"):
                self.statusBar().showMessage(str(self.loaded["directory"] / "native" / "model.inp"))
                return
            c = self.active_case()
            path = Q.QFileDialog.getExistingDirectory(
                self, "CalculiX input export parent"
            )
            if path:
                from .calculix import export_solid_input

                if self.value("analysis") == "Nonlinear static":
                    from .solid_nonlinear import export_nonlinear_input

                    self.statusBar().showMessage(
                        str(export_nonlinear_input(self.active_nonlinear(), path))
                    )
                elif self.value("analysis") != "Static":
                    from .solid_eigen import export_eigen_input

                    self.statusBar().showMessage(
                        str(export_eigen_input(self.active_eigen(), path))
                    )
                else:
                    self.statusBar().showMessage(str(export_solid_input(c, path)))
        except Exception as exc:
            self.error(exc)

    def csv(self):
        try:
            if not self.loaded and not self.eigen_loaded:
                raise ValueError("Solve or open a checked run first.")
            path = Q.QFileDialog.getExistingDirectory(
                self, "CSV export outside the run"
            )
            if path:
                from .solid_archives import export_solid_csv

                self.statusBar().showMessage(
                    str(
                        self.export_eigen_csv_ui(path)
                        if self.eigen_loaded
                        else export_solid_csv(self.loaded["directory"], path)
                    )
                )
        except Exception as exc:
            self.error(exc)

    def vtu(self):
        try:
            if not self.loaded and not self.eigen_loaded:
                raise ValueError("Solve or open a checked run first.")
            path, _ = Q.QFileDialog.getSaveFileName(
                self, "VTU export outside the run", "solid-result.vtu", "VTU (*.vtu)"
            )
            if path:
                from .solid_viewer import export_solid_vtu

                self.statusBar().showMessage(
                    str(
                        self.export_eigen_vtu_ui(path)
                        if self.eigen_loaded
                        else export_solid_vtu(self.loaded["directory"], path)
                    )
                )
        except Exception as exc:
            self.error(exc)

    def screenshot(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "Save viewport screenshot", "anvil-3d.png", "PNG (*.png)"
        )
        if path:
            self.plotter.screenshot(path)

    def closeEvent(self, event):
        if self.busy:
            if self.mesh_cancel is not None:
                self._closing = True
                self.cancel_mesh()
                event.ignore()
                return
            self.statusBar().showMessage(
                "Wait for the bounded mesh/solve job to finish before closing."
            )
            event.ignore()
            return
        self._closing = True
        self._first_view.stop()
        self.cad_view.timer.stop()
        self.eigen_timer.stop()
        self.timer.stop()
        self.plotter.close()
        if self._preset_directory is not None:
            self._preset_directory.cleanup()
            self._preset_directory = None
        super().closeEvent(event)


def main(argv=None):
    app = Q.QApplication.instance() or Q.QApplication(
        sys.argv if argv is None else argv
    )
    args = sys.argv if argv is None else argv
    printed = len(args) == 3 and args[1] == "--printed"
    window = SolidWorkbench(startup_preset=not printed)
    window.show()
    if printed:
        QtCore.QTimer.singleShot(0, lambda: window.open_printed(args[2]))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

