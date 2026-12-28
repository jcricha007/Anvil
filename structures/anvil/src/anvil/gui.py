"""Standalone desktop shell. All analysis is delegated to the public service."""

from queue import Empty, Queue
from threading import Event
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from .background import start_background
from .archives import read_run
from .branding import apply_tk_brand, load_logo

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .cases import PlateDefinition
from .inspection import probe_element, locate_element
from .io import export_run, export_study, export_project_study, read_case, write_case
from .models import AnalysisCase, CaseError
from .mystran import export_mystran
from .plotting import RESULT_FIELDS, draw_case, draw_study, draw_mesh
from .mesh_ui import MeshPanel
from .reporting import summarize_result
from .service import solve_case
from .studies import METRIC_LABELS, StudyRequest, run_mesh_study
from .project_studies import PROJECT_METRIC_LABELS, ProjectStudyLevel, ProjectStudyRequest, ProjectStudyRun, run_project_study

ALL_METRIC_LABELS = {**METRIC_LABELS, **PROJECT_METRIC_LABELS}
STUDY_METRICS = {label: key for key, label in ALL_METRIC_LABELS.items()}


class AnvilWorkbench(ttk.Frame):
    """May be mounted in an existing Tk host; it does not own the event loop."""

    def __init__(self, master):
        super().__init__(master, padding=12)
        self.pack(fill="both", expand=True)
        self.probed_element = None
        self.result_axes = None
        self.probe_enabled = tk.BooleanVar(value=True)
        self.case = None
        self.result = None
        self.plate = None
        self.mesh_project = None
        self.mesh_preview = None
        self.study = None
        self.revision = 0
        self.busy = False
        self._destroyed = False
        self._poll_token = None
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.job_kind = None
        self.cancel_event = Event()
        self.messages = Queue()
        self.status = tk.StringVar(value="Ready")
        self.backend = tk.StringVar(value="solidspy")
        self.native_executable = tk.StringVar(value="")
        self.kratos_python = tk.StringVar(value="")
        self.field = tk.StringVar(value="Von Mises stress")
        self.scale = tk.StringVar(value="1")
        self.band_distance = tk.StringVar(value="0.01")
        self.monitor_edge_region = tk.StringVar(value="")
        self.study_row_metric = "tip_displacement_m"
        self.study_metric = tk.StringVar(value="Tip displacement")
        self.study_tolerance = tk.StringVar(value="1")
        self.study_levels = tk.StringVar(value="4")
        self.study_caption = tk.StringVar(value="No mesh study has been run.")
        self.parameters = {}
        self.ui_font_family = tkfont.nametofont("TkDefaultFont").actual("family")
        self._build()
        apply_tk_brand(self)
        plate = PlateDefinition()
        self.set_case(plate.to_case(), plate=plate)
        self._schedule_poll()

    def open_solids(self):
        from .solid_desktop import launch_workbench
        try:launch_workbench()
        except Exception as exc:messagebox.showerror("3D workbench", str(exc), parent=self)

    def open_valinor(self):
        if self.busy:
            return
        try:
            from .valinor_launch import launch_browser

            launch_browser()
        except (ImportError, OSError, ValueError) as exc:
            messagebox.showerror("VALINOR", str(exc), parent=self)

    def open_classic_solids(self):
        from .solid_ui import SolidDialog
        SolidDialog(self)

    def open_engineering(self):
        from .engineering_ui import EngineeringDialog
        EngineeringDialog(self)

    def open_beam(self):
        from .beam_ui import BeamDialog
        BeamDialog(self)

    def _build(self):
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 12))
        self.brand_image = load_logo(self, width=100, height=74)
        ttk.Label(header, text="ANVIL", image=self.brand_image or "",
                  compound="none" if self.brand_image is not None else "left",
                  font=(self.ui_font_family, 24, "bold")).pack(side="left")
        from . import __version__
        ttk.Label(header, text=f"Structures  /  {__version__}", padding=(12, 0)).pack(side="left")
        ttk.Button(header, text="VALINOR", command=self.open_valinor).pack(side="right", padx=4)
        for text, command in (("3D solids", self.open_solids), ("Engineering", self.open_engineering), ("Beam benchmark", self.open_beam), ("Open run", self.open_run), ("Open case", self.open_case), ("Save case", self.save_case)):
            ttk.Button(header, text=text, command=command).pack(side="right", padx=4)
        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True)
        left, right = ttk.Frame(split, width=400), ttk.Frame(split)
        split.add(left, weight=1)
        split.add(right, weight=3)
        tabs = self.input_tabs = ttk.Notebook(left)
        tabs.pack(fill="both", expand=True)
        plate = ttk.Frame(tabs, padding=12)
        tabs.add(plate, text="Plate builder")
        self.mesh_panel = MeshPanel(tabs, on_preview=self.preview_mesh, on_build=self.build_mesh_case)
        tabs.add(self.mesh_panel, text="Mesh project")
        study = ttk.Frame(tabs, padding=12)
        tabs.add(study, text="Mesh study")
        ttk.Label(study, text="Automatic mesh refinement", font=(self.ui_font_family, 13, "bold")).pack(anchor="w")
        ttk.Label(study, text="Generate a plate or build a mesh project first.\nPlates double both divisions; mesh projects\nsplit each triangle into four. Edge groups\nfollow refinement. Node groups retain only\ntheir original points. Open a case to replace\nthe current study recipe.", wraplength=350).pack(anchor="w", pady=12)
        ttk.Label(study, text="Monitor response").pack(anchor="w")
        self.study_metric_combo = ttk.Combobox(study, textvariable=self.study_metric, state="readonly", values=list(METRIC_LABELS.values()), width=30)
        self.study_metric_combo.pack(fill="x", pady=(4, 8))
        ttk.Label(study, text="Monitor edge region (mesh projects only)").pack(anchor="w")
        self.monitor_combo = ttk.Combobox(study, textvariable=self.monitor_edge_region, state="disabled", width=30)
        self.monitor_combo.pack(fill="x", pady=(4, 8))
        ttk.Label(study, text="Successive-mesh tolerance [%]").pack(anchor="w")
        ttk.Entry(study, textvariable=self.study_tolerance).pack(fill="x", pady=(4, 12))
        ttk.Label(study, text="Maximum levels [3–8]").pack(anchor="w")
        ttk.Entry(study, textvariable=self.study_levels).pack(fill="x", pady=(4, 12))
        self.study_button = ttk.Button(study, text="Run mesh study · SolidsPy", command=self.start_study)
        self.study_button.pack(fill="x", pady=4)
        self.cancel_button = ttk.Button(study, text="Stop after current solve", command=self.cancel_study, state="disabled")
        self.cancel_button.pack(fill="x", pady=4)
        self.finest_button = ttk.Button(study, text="Load finest completed result", command=self.use_finest, state="disabled")
        self.finest_button.pack(fill="x", pady=4)
        self.export_study_button = ttk.Button(study, text="Export full study", command=self.export_mesh_study, state="disabled")
        self.export_study_button.pack(fill="x", pady=4)
        ttk.Label(study, text="At least 3 meshes are solved before the\nresponse tolerance can be met. It is a change\ncriterion, not a bound on solution error.\nPeak stress is reported separately.\nThe support band distance is set above the view.", wraplength=350).pack(anchor="w", pady=16)
        ttk.Label(plate, text="2D plane stress", font=(self.ui_font_family, 14, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(plate, text="Generate a new plate, or open a TRI3 case.\nAll inputs use SI units.").grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 12))
        self.mode = tk.StringVar(value="cantilever")
        ttk.Label(plate, text="Load / support preset").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Combobox(plate, textvariable=self.mode, values=["cantilever", "tension"], state="readonly", width=17).grid(row=2, column=1)
        specs = [("length_m", "Length [m]", "0.5"), ("height_m", "Height [m]", "0.1"),
                 ("thickness_m", "Thickness [m]", "0.005"),
                 ("young_modulus_pa", "Young's modulus [Pa]", "7e10"),
                 ("poisson_ratio", "Poisson ratio", "0.33"), ("force_n", "Total end force [N]", "-100"),
                 ("nx", "Length divisions", "24"), ("ny", "Height divisions", "6")]
        for row, (key, label, value) in enumerate(specs, start=3):
            var = tk.StringVar(value=value)
            self.parameters[key] = var
            ttk.Label(plate, text=label).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Entry(plate, textvariable=var, width=20).grid(row=row, column=1, sticky="ew")
        ttk.Button(plate, text="Generate plate → replace current case", command=self.generate).grid(row=11, column=0, columnspan=2, sticky="ew", pady=14)
        ttk.Label(plate, text="Cantilever: clamp left edge, end force in y.\nTension: left ux fixed, lower-left uy fixed,\nend force in x. Positive force points +x / +y.\nEnd forces are distributed over the right edge.",
                  wraplength=350).grid(row=12, column=0, columnspan=2, sticky="w")
        ttk.Label(plate, text="Plate builder values create a new case.\nOpened cases are independent\nof these preset fields.", wraplength=350).grid(row=13, column=0, columnspan=2, sticky="w", pady=16)
        plate.columnconfigure(1, weight=1)
        solver_controls = ttk.Frame(right)
        solver_controls.pack(fill="x", padx=(10, 0), pady=(0, 6))
        ttk.Label(solver_controls, text="Solver").pack(side="left", padx=4)
        self.backend_combo = ttk.Combobox(solver_controls, textvariable=self.backend,
            values=["solidspy", "mystran", "kratos"], state="readonly", width=12)
        self.backend_combo.pack(side="left", padx=4)
        self.backend_combo.bind("<<ComboboxSelected>>", lambda _: self._sync_buttons())
        self.native_button = ttk.Button(solver_controls, text="Select MYSTRAN executable", command=self.select_native_executable)
        self.native_button.pack(side="left", padx=4)
        controls = ttk.Frame(right)
        controls.pack(fill="x", padx=(10, 0))
        ttk.Button(controls, text="Validate / preview", command=self.preview).pack(side="left", padx=4)
        self.solve_button = ttk.Button(controls, text="Solve", command=self.solve)
        self.solve_button.pack(side="left", padx=4)
        self.export_button = ttk.Button(controls, text="Export run", command=self.export, state="disabled")
        self.export_button.pack(side="left", padx=4)
        self.mystran_button = ttk.Button(controls, text="Export MYSTRAN input", command=self.export_mystran_input)
        self.mystran_button.pack(side="left", padx=4)
        view_controls = ttk.Frame(right)
        view_controls.pack(fill="x", padx=14, pady=8)
        view = ttk.Combobox(view_controls, textvariable=self.field, state="readonly",
                            values=[*RESULT_FIELDS, "Mesh study history"], width=29)
        view.pack(side="left")
        view.bind("<<ComboboxSelected>>", lambda _: self.redraw())
        ttk.Label(view_controls, text="Deformation ×").pack(side="left", padx=(12, 4))
        ttk.Entry(view_controls, textvariable=self.scale, width=8).pack(side="left")
        ttk.Label(view_controls, text="Support band [m]").pack(side="left", padx=(10, 4))
        ttk.Entry(view_controls, textvariable=self.band_distance, width=7).pack(side="left")
        ttk.Button(view_controls, text="Update view", command=self.redraw).pack(side="left", padx=4)
        probe_controls = ttk.Frame(right)
        probe_controls.pack(fill="x", padx=14)
        self.probe_toggle = ttk.Checkbutton(probe_controls, text="Probe elements · click mesh", variable=self.probe_enabled)
        self.probe_toggle.pack(side="left")
        self.clear_probe_button = ttk.Button(probe_controls, text="Clear probe", command=self.clear_probe)
        self.clear_probe_button.pack(side="left", padx=8)
        ttk.Label(probe_controls, text="Global XY · element IDs start at 0").pack(side="left")
        self.figure = Figure(figsize=(8, 5), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=right)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        toolbar_frame = ttk.Frame(right)
        toolbar_frame.pack(fill="x")
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.canvas.mpl_connect("button_press_event", self._on_probe_click)
        outputs = ttk.Notebook(right)
        outputs.pack(fill="x", padx=12, pady=8)
        summary_panel, study_panel = ttk.Frame(outputs), ttk.Frame(outputs)
        outputs.add(summary_panel, text="Current case results")
        outputs.add(study_panel, text="Mesh study levels")
        self.summary = tk.Text(summary_panel, height=10, wrap="word", font="TkFixedFont", state="disabled")
        scroll = ttk.Scrollbar(summary_panel, command=self.summary.yview)
        scroll.pack(side="right", fill="y")
        self.summary.configure(yscrollcommand=scroll.set)
        self.summary.pack(fill="both", expand=True)
        self.probe_panel = ttk.Frame(outputs)
        outputs.add(self.probe_panel, text="Element probe")
        self.probe_text = tk.Text(self.probe_panel, height=10, wrap="word", font="TkFixedFont", state="disabled")
        probe_scroll = ttk.Scrollbar(self.probe_panel, command=self.probe_text.yview)
        probe_scroll.pack(side="right", fill="y")
        self.probe_text.configure(yscrollcommand=probe_scroll.set)
        self.probe_text.pack(fill="both", expand=True)
        self._reset_probe()
        self.evidence_panel = ttk.Frame(outputs, padding=8)
        outputs.add(self.evidence_panel, text="Engineering evidence")
        ttk.Label(self.evidence_panel, text="Structural evidence", font=(self.ui_font_family, 13, "bold")).pack(anchor="w")
        ttk.Label(self.evidence_panel, text="Solver completion, equilibrium, mesh refinement, and physical validation are reported separately.").pack(anchor="w", pady=(3, 8))
        self.evidence_tree = ttk.Treeview(self.evidence_panel, columns=("state", "detail"), show="tree headings", height=4)
        self.evidence_tree.heading("#0", text="Claim"); self.evidence_tree.heading("state", text="State"); self.evidence_tree.heading("detail", text="Evidence / limitation")
        self.evidence_tree.column("#0", width=170); self.evidence_tree.column("state", width=100); self.evidence_tree.column("detail", width=600)
        self.evidence_tree.pack(fill="both", expand=True)
        self._refresh_evidence()
        columns = ("level", "mesh", "tip", "magnitude", "change", "raw", "outside")
        ttk.Label(study_panel, textvariable=self.study_caption).pack(anchor="w", pady=4)
        self.study_table = ttk.Treeview(study_panel, columns=columns, show="headings", height=9)
        headings = ("Level", "Divisions / nodes", "Tip / region [mm]", "Max |u| [mm]", "Change [%]", "Raw VM [MPa]", "Outside band [MPa]")
        for col, label in zip(columns, headings):
            self.study_table.heading(col, text=label)
            self.study_table.column(col, width=100, minwidth=60, anchor="e")
        xscroll = ttk.Scrollbar(study_panel, orient="horizontal", command=self.study_table.xview)
        yscroll = ttk.Scrollbar(study_panel, command=self.study_table.yview)
        xscroll.pack(side="bottom", fill="x")
        yscroll.pack(side="right", fill="y")
        self.study_table.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        self.study_table.pack(fill="both", expand=True)
        self.outputs = outputs
        ttk.Label(self, textvariable=self.status).pack(anchor="w", pady=(8, 0))

    def _summary(self, text):
        self.summary.configure(state="normal")
        self.summary.delete("1.0", "end")
        self.summary.insert("1.0", text)
        self.summary.configure(state="disabled")

    def _refresh_evidence(self):
        from .engineering_evidence import summarize
        self.evidence_tree.delete(*self.evidence_tree.get_children())
        for claim, state, detail in summarize(self.result, self.study):
            self.evidence_tree.insert("", "end", text=claim, values=(state, detail))

    def _probe_message(self, text):
        self.probe_text.configure(state="normal")
        self.probe_text.delete("1.0", "end")
        self.probe_text.insert("1.0", text)
        self.probe_text.configure(state="disabled")

    def _reset_probe(self):
        self.probed_element = None
        self.result_axes = None
        self._probe_message("Click inside a solved element to inspect raw values.\nIDs are zero-based; geometry uses reference coordinates.\nStress/strain are unsmoothed global XY values; γxy is engineering shear.\nPan/zoom mode temporarily suspends probing.")

    def clear_probe(self):
        if self.busy:
            return
        self._reset_probe()
        self._sync_buttons()
        self.redraw()

    def _on_probe_click(self, event):
        if (self.busy or not self.probe_enabled.get() or self.result is None or self.case is None
                or self.result_axes is None or event.inaxes is not self.result_axes
                or event.button != 1 or self.toolbar.mode or event.xdata is None or event.ydata is None):
            return
        try:
            element = locate_element(self.case, (event.xdata, event.ydata), result=self.result,
                                     deformation_scale=float(self.scale.get()))
            self.probed_element = element
            if element is None:
                self._probe_message("No displayed element at this point. Click inside the mesh.")
            else:
                value = probe_element(self.case, self.result, element)
                self._probe_message(
                    f"Element {value.element_id} (zero-based); nodes {value.node_ids}\n"
                    f"Solver: {value.backend} {value.backend_version}\n"
                    f"Reference centroid [m]: {value.centroid_m}; area: {value.area_m2:.8g} m²\n"
                    f"σxx: {value.stress_xx_pa/1e6:.8g} MPa; σyy: {value.stress_yy_pa/1e6:.8g} MPa\n"
                    f"τxy: {value.shear_xy_pa/1e6:.8g} MPa; von Mises: {value.von_mises_pa/1e6:.8g} MPa\n"
                    f"εxx: {value.strain_xx*1e6:.8g} µstrain; εyy: {value.strain_yy*1e6:.8g} µstrain\n"
                    f"γxy (engineering): {value.engineering_shear_xy*1e6:.8g} µstrain\n"
                    "Raw global XY fields, independent of contour/support-band filtering.\n"
                    + "\n".join(f"Node {node}: u={tuple(v*1000 for v in displacement)} mm"
                                for node, displacement in zip(value.node_ids, value.nodal_displacement_m)))
            self.redraw()
            self._sync_buttons()
            self.outputs.select(self.probe_panel)
        except Exception as exc:
            messagebox.showerror("Unable to probe element", str(exc), parent=self)

    def set_case(self, case, *, plate=None, mesh_project=None):
        case = AnalysisCase.model_validate(case.model_dump())
        self._reset_probe()
        self.revision += 1
        self.case, self.result = case, None
        self.plate, self.study = plate, None
        self.mesh_project = mesh_project.model_copy(deep=True) if mesh_project is not None else None
        self.mesh_preview = None
        self.cancel_event.set()
        self.study_table.delete(*self.study_table.get_children())
        self.study_caption.set("No mesh study has been run for this case.")
        self._sync_buttons()
        self._summary(f"{case.name}\n{len(case.nodes)} nodes · {len(case.triangles)} TRI3 elements\n"
                      "SI: metres, newtons, pascals. No solution computed.")
        self.status.set("Case ready — validate or solve")
        self._refresh_evidence()
        self.redraw()

    def build_mesh_case(self, project, case):
        self.set_case(case, mesh_project=project)

    def preview_mesh(self, mesh, region_kind=None, region_name=None):
        self._reset_probe()
        self.revision += 1
        self.case = self.result = self.plate = self.study = self.mesh_project = None
        self.mesh_preview = (mesh.model_copy(deep=True), region_kind, region_name)
        self.cancel_event.set()
        self.study_table.delete(*self.study_table.get_children())
        self.study_caption.set("Mesh preview — no generated-plate study available.")
        self._sync_buttons()
        self._summary(f"{mesh.name}\n{len(mesh.nodes)} nodes · {len(mesh.triangles)} TRI3\n"
                      "Assign named supports / loads, then build an analysis case.")
        self.status.set("Mesh preview — build an analysis case before solving")
        self.redraw()

    def _read_case(self):
        if self.case is None:
            raise CaseError("Generate, open or build an analysis case first.")
        return AnalysisCase.model_validate(self.case.model_dump())

    def generate(self):
        try:
            params = {key: (int(var.get()) if key in {"nx", "ny"} else float(var.get()))
                      for key, var in self.parameters.items()}
            plate = PlateDefinition(**params, mode=self.mode.get())
            self.set_case(plate.to_case(), plate=plate)
        except Exception as exc:
            messagebox.showerror("Invalid plate inputs", str(exc), parent=self)

    def open_case(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("ANVIL case", "*.json")])
        if path:
            try:
                self.set_case(read_case(path))
            except Exception as exc:
                messagebox.showerror("Unable to open case", str(exc), parent=self)

    def open_run_path(self, path):
        loaded = read_run(path)
        self.band_distance.set(str(loaded.summary.support_exclusion_distance_m))
        self.set_case(loaded.case, mesh_project=loaded.mesh_project)
        if loaded.mesh_project is not None:
            self.mesh_panel.load_project(loaded.mesh_project, preview=False)
        self.result = loaded.result
        self.field.set("Displacement magnitude")
        self._sync_buttons()
        self.redraw()
        self.status.set(f"Opened verified run: {loaded.case.name} · ANVIL {loaded.result.application_version} · {loaded.result.backend} {loaded.result.backend_version}")

    def open_run(self):
        path = filedialog.askdirectory(parent=self, title="Open an exported analysis run folder")
        if path:
            try:
                self.open_run_path(path)
            except Exception as exc:
                messagebox.showerror("Unable to open run", str(exc), parent=self)

    def save_case(self):
        try:
            case = self._read_case()
            path = filedialog.asksaveasfilename(parent=self, defaultextension=".json", filetypes=[("ANVIL case", "*.json")])
            if path:
                write_case(case, path, overwrite=True)
                self.status.set(f"Saved {path}")
        except Exception as exc:
            messagebox.showerror("Unable to save case", str(exc), parent=self)

    def preview(self):
        try:
            self.case = self._read_case()
            self.redraw()
            self.status.set(f"Valid case: {len(self.case.nodes)} nodes / {len(self.case.triangles)} triangles")
        except Exception as exc:
            messagebox.showerror("Invalid case", str(exc), parent=self)

    def select_native_executable(self):
        if self.busy:
            return
        backend = self.backend.get()
        if backend not in {"mystran", "kratos"}:
            return
        kratos = backend == "kratos"
        label = "Kratos Python interpreter" if kratos else "MYSTRAN 19 executable"
        path = filedialog.askopenfilename(parent=self, title=f"Select {label}")
        if path:
            (self.kratos_python if kratos else self.native_executable).set(path)
            self.status.set(f"Selected {label}: {path}")

    def solve(self):
        if self.busy:
            return
        try:
            case = self._read_case()
        except Exception as exc:
            messagebox.showerror("Invalid case", str(exc), parent=self)
            return
        self.case = case
        backend = self._configured_backend()
        self._start_job("solve", lambda _: solve_case(case, backend=backend))

    def _configured_backend(self):
        if self.backend.get() == "mystran":
            from .backends.mystran import MystranBackend
            return MystranBackend(executable=self.native_executable.get() or None)
        if self.backend.get() == "kratos":
            from .backends.kratos import KratosBackend
            return KratosBackend(python=self.kratos_python.get() or None)
        return self.backend.get()

    def _sync_buttons(self):
        self.probe_toggle.configure(state="disabled" if self.busy else "normal")
        self.clear_probe_button.configure(state="disabled" if self.busy or self.probed_element is None else "normal")
        self.study_button.configure(text=f"Run mesh study · {dict(solidspy='SolidsPy', mystran='MYSTRAN', kratos='Kratos').get(self.backend.get(), self.backend.get())}")
        self.backend_combo.configure(state="disabled" if self.busy else "readonly")
        self.native_button.configure(
            text="Select Kratos Python interpreter" if self.backend.get() == "kratos" else "Select MYSTRAN executable",
            state="normal" if self.backend.get() in {"mystran", "kratos"} and not self.busy else "disabled")
        self.solve_button.configure(state="disabled" if self.busy or self.case is None else "normal")
        self.mystran_button.configure(state="disabled" if self.busy or self.case is None else "normal")
        self.study_button.configure(state="normal" if (self.plate is not None or self.mesh_project is not None) and not self.busy else "disabled")
        self.cancel_button.configure(state="normal" if self.busy and self.job_kind in {"study", "project-study"} else "disabled")
        labels = PROJECT_METRIC_LABELS if self.mesh_project is not None else METRIC_LABELS
        self.study_metric_combo.configure(values=list(labels.values()), state="disabled" if self.busy else "readonly")
        if self.study_metric.get() not in labels.values():
            self.study_metric.set("Strain energy" if self.mesh_project is not None else "Tip displacement")
        regions = list(self.mesh_project.mesh.edge_regions) if self.mesh_project is not None else []
        self.monitor_combo.configure(values=regions, state="readonly" if regions and not self.busy else "disabled")
        if self.monitor_edge_region.get() not in regions:
            loads = [*self.mesh_project.setup.edge_forces, *self.mesh_project.setup.edge_tractions] if self.mesh_project else []
            self.monitor_edge_region.set(loads[0].region if loads else (regions[0] if regions else ""))
        self.export_button.configure(state="normal" if self.result is not None and not self.busy else "disabled")
        self.export_study_button.configure(state="normal" if self.study is not None and not self.busy else "disabled")
        self.finest_button.configure(state="normal" if self.study is not None and self.study.results and not self.busy else "disabled")

    def _start_job(self, kind, operation):
        self._reset_probe()
        self.result, self.study = None, None
        self._refresh_evidence()
        self.study_table.delete(*self.study_table.get_children())
        self.busy, self.job_kind = True, kind
        self.cancel_event.clear()
        self._sync_buttons()
        self._summary("Solving current case…" if kind == "solve" else "Mesh study running. See Mesh study levels for progress.")
        self.status.set(f"Solving with {self.backend.get()}…" if kind == "solve" else f"Running mesh study with {self.backend.get()}…")
        self.redraw()
        revision, case, messages = self.revision, self.case, self.messages
        backend_name = self.backend.get()
        def worker():
            try:
                payload = operation(lambda row: messages.put(("progress", revision, row)))
                messages.put(("done", revision, kind, case, payload, None))
            except Exception as exc:
                error = str(exc)
                if backend_name == "kratos":
                    error = ("Kratos native solve failed. Select a Python interpreter with the qualified "
                             "Kratos 10.4.4 packages, or set ANVIL_KRATOS_PYTHON. "
                             "No fallback solver was run.\n\n" + error)
                messages.put(("done", revision, kind, case, None, error))
        self.worker_thread = start_background(worker)

    def start_study(self):
        if self.busy or (self.plate is None and self.mesh_project is None):
            return
        try:
            backend = self._configured_backend()
            settings = dict(backend=self.backend.get(), metric=STUDY_METRICS[self.study_metric.get()],
                            tolerance_relative=float(self.study_tolerance.get())/100,
                            max_levels=int(self.study_levels.get()),
                            support_exclusion_distance_m=float(self.band_distance.get()))
            if self.mesh_project is not None:
                request = ProjectStudyRequest(project=self.mesh_project.model_copy(deep=True),
                    monitor_edge_region=self.monitor_edge_region.get() or None, **settings)
                kind, runner = "project-study", run_project_study
            else:
                request = StudyRequest(plate=self.plate.model_copy(deep=True), **settings)
                kind, runner = "study", run_mesh_study
        except Exception as exc:
            messagebox.showerror("Invalid study settings", str(exc), parent=self)
            return
        self.study_row_metric = request.metric
        self.outputs.select(1)
        self.study_caption.set(f"Solver: {request.backend}; monitor: {self.study_metric.get()}; region {getattr(request, 'monitor_edge_region', None) or 'plate end'}; tolerance {100*request.tolerance_relative:g}%; support band {request.support_exclusion_distance_m:g} m")
        cancelled = self.cancel_event.is_set
        self._start_job(kind, lambda progress: runner(request, backend=backend, progress=progress, cancelled=cancelled))

    def cancel_study(self):
        self.cancel_event.set()
        self.status.set("Stop requested — waiting for the current solve to finish")

    def _study_row(self, row):
        change = "—" if row.metric_change_relative is None else f"{100*row.metric_change_relative:.3g}"
        outside = "Unavailable" if row.away_from_supports_max_von_mises_pa is None else f"{row.away_from_supports_max_von_mises_pa/1e6:.6g}"
        project_row = isinstance(row, ProjectStudyLevel)
        mesh_label = f"{row.nodes:,} nodes" if project_row else f"{row.nx} × {row.ny}"
        tip = getattr(row, self.study_row_metric) if project_row and self.study_row_metric.startswith("region_mean") else (None if project_row else row.tip_displacement_m)
        tip_label = "—" if tip is None else f"{tip*1000:.6g}"
        self.study_table.insert("", "end", values=(row.level, mesh_label, tip_label,
                                f"{row.max_displacement_m*1000:.6g}", change, f"{row.global_max_von_mises_pa/1e6:.6g}", outside))

    def _show_result_summary(self):
        if self.result is None:
            return
        s = summarize_result(self.case, self.result, support_exclusion_distance_m=float(self.band_distance.get()))
        outside = "Unavailable" if s.away_from_supports_max_von_mises_pa is None else f"{s.away_from_supports_max_von_mises_pa/1e6:.6g} MPa"
        u, v = s.displacement_at_max_node_m
        self._summary(f"Solver: {self.result.backend} {self.result.backend_version}\n"
                      f"Current case: {len(self.case.nodes)} nodes / {len(self.case.triangles)} triangles\n"
                      f"Max |u|: {s.max_displacement_m*1000:.6g} mm at node {s.max_displacement_node} {s.max_displacement_location_m}\n"
                      f"At that node: ux={u*1000:.6g} mm, uy={v*1000:.6g} mm\n"
                      f"Max |ux|: {s.max_abs_ux_m*1000:.6g} mm  |  Max |uy|: {s.max_abs_uy_m*1000:.6g} mm\n"
                      f"Raw peak VM: {s.global_max_von_mises_pa/1e6:.6g} MPa at element {s.global_peak_element}\n"
                      f"Peak centroid [m]: {s.global_peak_centroid_m}; in support band: {s.global_peak_in_support_band}\n"
                      f"Outside {s.support_exclusion_distance_m:g} m support band: {outside} ({s.included_elements} elements)\n"
                      f"Strain energy: {self.result.strain_energy_j:.6g} J; residual: {self.result.free_residual_relative:.3g}\n"
                      f"Force / moment balance: {self.result.force_balance_relative:.3g} / {self.result.moment_balance_relative:.3g}\n"
                      + "\n".join(s.warnings))

    def use_finest(self):
        if self.study is None or not self.study.results or self.busy:
            return
        run, row = self.study, self.study.report.levels[-1]
        if isinstance(run, ProjectStudyRun):
            project = run.projects[-1]
            self.set_case(run.cases[-1], mesh_project=project)
            self.mesh_panel.load_project(project, preview=False)
        else:
            plate = PlateDefinition.model_validate(dict(run.report.request.plate.model_dump(), nx=row.nx, ny=row.ny))
            self.set_case(run.cases[-1], plate=plate)
        self.study_row_metric = run.report.request.metric
        self.study, self.result = run, run.results[-1]
        self.study_caption.set(f"{run.report.request.backend}; {run.report.stop_reason.replace('_', ' ')}; monitor {ALL_METRIC_LABELS[run.report.request.metric]}; region {getattr(run.report.request, 'monitor_edge_region', None) or 'plate end'}; band {run.report.request.support_exclusion_distance_m:g} m")
        self.band_distance.set(str(run.report.request.support_exclusion_distance_m))
        for level in run.report.levels:
            self._study_row(level)
        self.field.set("Displacement magnitude")
        self._sync_buttons()
        self.outputs.select(0)
        self.redraw()
        self.status.set(f"Loaded finest completed result: {row.nodes:,} nodes / {row.elements:,} triangles")

    def _schedule_poll(self):
        if not self._destroyed:
            self._poll_token = self.after(100, self._poll)

    def _on_destroy(self, event):
        if event.widget is not self or self._destroyed:
            return
        self._destroyed = True
        self.cancel_event.set()
        if self._poll_token is not None:
            token, self._poll_token = self._poll_token, None
            try:
                self.after_cancel(token)
            except tk.TclError:
                pass

    def _poll(self):
        self._poll_token = None
        if self._destroyed:
            return
        try:
            item = self.messages.get_nowait()
            if item[0] == "progress":
                _, revision, row = item
                if revision == self.revision:
                    self._study_row(row)
                    self.status.set(f"Mesh study · {row.backend} {row.backend_version}: level {row.level} complete ({row.nodes:,} nodes / {row.elements:,} triangles)")
                self._schedule_poll()
                return
            _, revision, kind, case, payload, error = item
            self.busy = False
            if revision != self.revision:
                self.status.set("Case changed during solve — previous result discarded")
            elif error:
                self.status.set("Solve failed")
                self._summary(error)
                messagebox.showerror("Solve failed", error, parent=self)
            else:
                self.case = case
                if kind in {"study", "project-study"}:
                    self.study = payload
                    self.study_caption.set(f"{payload.report.request.backend}; {payload.report.stop_reason.replace('_', ' ')}; monitor {ALL_METRIC_LABELS[payload.report.request.metric]}; region {getattr(payload.report.request, 'monitor_edge_region', None) or 'plate end'}; band {payload.report.request.support_exclusion_distance_m:g} m")
                    self.result = payload.results[0] if payload.results else None
                    self.field.set("Mesh study history")
                    if payload.report.stop_reason == "solver_failed":
                        self.status.set(f"Study failed at level {payload.report.failed_level}; {len(payload.results)} completed levels retained.")
                        self._summary(f"Study failed at level {payload.report.failed_level}.\n{payload.report.failure}\nCompleted levels retained: {len(payload.results)}")
                        messagebox.showerror("Study solve failed", payload.report.failure, parent=self)
                    else:
                        self.status.set(f"Study · {payload.report.request.backend} stopped: {payload.report.stop_reason.replace('_', ' ')}. Load finest result to inspect it.")
                else:
                    self.result = payload
                    self.outputs.select(0)
                    self.status.set(f"Solved · {payload.backend} {payload.backend_version} · export ready")
                self.redraw()
            self._sync_buttons()
            self._refresh_evidence()
        except Empty:
            pass
        self._schedule_poll()

    def redraw(self):
        self.result_axes = None
        if self.case is None:
            if self.mesh_preview is not None:
                draw_mesh(self.figure, *self.mesh_preview)
                self.canvas.draw_idle()
            return
        try:
            import math
            distance = float(self.band_distance.get())
            if not math.isfinite(distance) or distance < 0:
                raise ValueError("Support band must be finite and nonnegative metres.")
            if self.field.get() == "Mesh study history" and self.study is not None:
                draw_study(self.figure, self.study.report)
                self.canvas.draw_idle()
                self._show_result_summary()
                return
            scale = float(self.scale.get())
            if not math.isfinite(scale) or scale < 0:
                raise ValueError("Deformation scale must be finite and nonnegative.")
            field = "Mesh" if self.field.get() == "Mesh study history" else self.field.get()
            self.result_axes = draw_case(self.figure, self.case, self.result, field=field, deformation_scale=scale,
                      support_exclusion_distance_m=distance, selected_element=self.probed_element)
            self.canvas.draw_idle()
            self._show_result_summary()
        except Exception as exc:
            messagebox.showerror("Unable to draw view", str(exc), parent=self)

    def export(self):
        if self.result is None:
            return
        root = filedialog.askdirectory(parent=self, title="Choose parent folder for a new analysis run")
        if root:
            try:
                folder = export_run(self.case, self.result, root,
                                    support_exclusion_distance_m=float(self.band_distance.get()), mesh_project=self.mesh_project)
                self.status.set(f"Exported {folder}")
            except Exception as exc:
                messagebox.showerror("Unable to export", str(exc), parent=self)

    def export_mystran_input(self):
        if self.busy:
            return
        try:
            case = self._read_case()
            root = filedialog.askdirectory(parent=self, title="Export MYSTRAN input (no native solve)")
            if root:
                folder = export_mystran(case, root, mesh_project=self.mesh_project)
                self.status.set(f"MYSTRAN input exported; native solver not run · {folder}")
        except Exception as exc:
            messagebox.showerror("Unable to export MYSTRAN input", str(exc), parent=self)

    def export_mesh_study(self):
        if self.study is None or self.busy:
            return
        root = filedialog.askdirectory(parent=self, title="Choose parent folder for the complete mesh study")
        if root:
            try:
                exporter = export_project_study if isinstance(self.study, ProjectStudyRun) else export_study
                folder = exporter(self.study, root)
                self.status.set(f"Exported study: {folder}")
            except Exception as exc:
                messagebox.showerror("Unable to export study", str(exc), parent=self)


def main(*, initial=None):
    root = tk.Tk()
    root.title("ANVIL — Structural Analysis")
    root.geometry("1320x850")
    root.minsize(1050, 720)
    app = AnvilWorkbench(root)
    if initial is not None:
        kind, model = initial
        if kind == "plane_stress":
            app.set_case(model)
        else:
            if kind == "planar_mesh":
                from .regions import MeshProject

                model = MeshProject(name=model.name, mesh=model)
            app.mesh_panel.load_project(model)
            app.input_tabs.select(app.mesh_panel)
    if app.brand_image is not None:
        root.iconphoto(True, app.brand_image)
    root.mainloop()


if __name__ == "__main__":
    main()


