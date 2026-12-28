"""3D solid desktop workflow; computation workers never capture Tk objects."""

import os, queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
from .background import start_background
from .solids import (
    SolidGeometry,
    SolidMesh,
    SolidCase,
    SolidSupport,
    SolidForce,
    SolidSurfaceLoad,
    solid_preset,
)
from .io import read_utf8_text, write_json_record


from .solid_jobs import solid_worker


class SolidDialog(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("ANVIL · 3D solids")
        self.geometry("1220x850")
        self.minsize(1050, 700)
        self.mesh = None
        self.mesh_folder = None
        self.case = None
        self.loaded = None
        self.busy = False
        self.messages = queue.Queue()
        self.controls = []
        self.viewer_processes = []
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body, text="3D solid analysis", font=("TkDefaultFont", 18, "bold")
        ).pack(anchor="w")
        ttk.Label(
            body,
            text="SI units · quadratic tetrahedra · PyCCX / CalculiX 2.23 · separate PyVista / VTK viewer",
        ).pack(anchor="w")
        panes = ttk.Panedwindow(body, orient="horizontal")
        panes.pack(fill="both", expand=True, pady=10)
        host = ttk.Frame(panes)
        canvas = tk.Canvas(host, width=450, highlightthickness=0)
        scroll = ttk.Scrollbar(host, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        editor = ttk.Frame(canvas, padding=5)
        window = canvas.create_window((0, 0), window=editor, anchor="nw")
        editor.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.bind(
            "<Configure>", lambda e: canvas.itemconfigure(window, width=e.width)
        )
        review = ttk.Frame(panes, padding=8)
        panes.add(host, weight=0)
        panes.add(review, weight=1)
        self.values = {}

        def entry(label, name, default):
            row = ttk.Frame(editor)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, width=25).pack(side="left")
            v = tk.StringVar(value=str(default))
            self.values[name] = v
            w = ttk.Entry(row, textvariable=v)
            w.pack(side="left", fill="x", expand=True)
            self.controls.append(w)

        def combo(label, name, choices, default):
            row = ttk.Frame(editor)
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=label, width=25).pack(side="left")
            v = tk.StringVar(value=default)
            self.values[name] = v
            w = ttk.Combobox(row, textvariable=v, values=choices, state="readonly")
            w.pack(side="left", fill="x", expand=True)
            self.controls.append(w)
            return w

        def button(label, command):
            w = ttk.Button(editor, text=label, command=command)
            w.pack(fill="x", pady=3)
            self.controls.append(w)

        combo("Geometry", "shape", ["box", "cylinder", "step"], "box")
        for label, key, value in [
            ("Length m", "length", 0.3),
            ("Width m (box)", "width", 0.05),
            ("Height m (box)", "height", 0.05),
            ("Radius m (cylinder)", "radius", 0.025),
            ("Target mesh size m", "size", 0.025),
        ]:
            entry(label, key, value)
        combo("STEP source units", "units", ["mm", "m", "cm", "in"], "mm")
        entry("STEP file", "step", "")
        button("Choose STEP from SolidWorks...", self.choose_step)
        button("Generate volume mesh", self.generate)
        ttk.Separator(editor).pack(fill="x", pady=8)
        entry("Young modulus Pa", "E", 70e9)
        entry("Poisson ratio", "nu", 0.3)
        self.support_combo = combo("Fixed face region", "support", [], "xmin")
        self.load_combo = combo("Load face region", "load", [], "xmax")
        combo(
            "Surface load type",
            "loadtype",
            ["Total vector force", "Inward pressure"],
            "Total vector force",
        )
        for label, key, value in [
            ("Total force X N", "fx", 0),
            ("Total force Y N", "fy", 0),
            ("Total force Z N", "fz", -100),
            ("Inward pressure Pa", "pressure", 0),
        ]:
            entry(label, key, value)
        button("Apply face supports and loads", self.apply_setup)
        button("Use exact tension benchmark supports", self.tension_setup)
        entry("Nodal force ID (zero-based)", "node", 0)
        button("Add XYZ force above to this node", self.add_force)
        ttk.Separator(editor).pack(fill="x", pady=8)
        entry(
            "CalculiX executable",
            "executable",
            os.environ.get("ANVIL_CALCULIX_EXECUTABLE", ""),
        )
        button("Choose CalculiX executable...", self.choose_executable)
        button("Solve 3D model", self.solve)
        button("Three-mesh cantilever study (geometry)", self.study)
        for label, command in [
            ("Open model...", self.open_case),
            ("Save model...", self.save_case),
            ("Export CalculiX input...", self.export_input),
            ("Open saved solid run...", self.open_run),
            ("Preview mesh / face names", self.preview),
            ("View checked 3D results", self.view),
            ("Export result CSV...", self.csv),
            ("Export result VTU...", self.vtu),
            ("Copy verified run...", self.copy),
        ]:
            button(label, command)
        self.status = tk.StringVar(value="Generate a mesh or open a saved 3D model.")
        ttk.Label(review, textvariable=self.status, wraplength=620).pack(
            anchor="w", pady=5
        )
        self.summary = tk.Text(
            review, wrap="word", font=("TkFixedFont", 10), state="disabled"
        )
        self.summary.pack(fill="both", expand=True)
        self._show(
            "Workflow: generate a box/cylinder or import one watertight STEP solid; preview named faces; apply material, supports and loads; solve; review and export.\n\nPositive pressure acts into the solid. A total vector force is distributed as a consistent quadratic surface traction.\n\nF field · C clip · S section · R reset · Right-click node probe in the viewer.\n\nLinear elastic small displacement only. Review unaveraged Gauss-point stress and mesh sensitivity near clamps/corners."
        )
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _show(self, text):
        self.summary.configure(state="normal")
        self.summary.delete("1.0", "end")
        self.summary.insert("1.0", text)
        self.summary.configure(state="disabled")

    def _error(self, exc):
        messagebox.showerror("3D solids", str(exc), parent=self)

    def geometry_request(self):
        v = self.values
        return SolidGeometry(
            shape=v["shape"].get(),
            length_m=float(v["length"].get()),
            width_m=float(v["width"].get()),
            height_m=float(v["height"].get()),
            radius_m=float(v["radius"].get()),
            mesh_size_m=float(v["size"].get()),
            step_units=v["units"].get(),
        )

    def choose_step(self):
        p = filedialog.askopenfilename(
            parent=self, filetypes=[("STEP solid", "*.step *.stp")]
        )
        if p:
            self.values["step"].set(p)
            self.values["shape"].set("step")

    def choose_executable(self):
        p = filedialog.askopenfilename(
            parent=self, title="CalculiX 2.23 native executable"
        )
        if p:
            self.values["executable"].set(p)

    def _start(self, action, request, **options):
        if self.busy:
            return
        self.busy = True
        self.status.set("Working: " + action + "...")
        messages = self.messages
        for w in self.controls:
            w.configure(state="disabled")
        start_background(
            lambda: solid_worker(
                messages, action, request, Path("runs").resolve(), options
            )
        )

    def generate(self):
        try:
            self._start(
                "mesh",
                self.geometry_request(),
                step_file=self.values["step"].get() or None,
            )
        except Exception as exc:
            self._error(exc)

    def _mesh_ready(self, mesh, folder=None):
        self.mesh = mesh
        self.mesh_folder = folder
        self.case = None
        self.loaded = None
        names = list(mesh.face_regions)
        self.support_combo.configure(values=names)
        self.load_combo.configure(values=names)
        self.values["support"].set(
            "xmin" if "xmin" in names else (names[0] if names else "")
        )
        self.values["load"].set(
            "xmax" if "xmax" in names else (names[-1] if names else "")
        )
        self.status.set(
            f"{len(mesh.nodes)} nodes · {len(mesh.tetrahedra)} C3D10 elements"
        )
        self._show(
            "\n".join(
                f"{name}: {len(group)} exterior facets"
                for name, group in mesh.face_regions.items()
            )
            + "\n\nPreview the mesh to identify CAD face names, then apply supports and loads."
        )

    def apply_setup(self):
        try:
            if self.mesh is None:
                raise ValueError("Generate or open a solid mesh first.")
            from .models import Material

            v = self.values
            load = (
                SolidSurfaceLoad(
                    region=v["load"].get(), pressure_pa=float(v["pressure"].get())
                )
                if v["loadtype"].get() == "Inward pressure"
                else SolidSurfaceLoad(
                    region=v["load"].get(),
                    total_force_n=tuple(float(v[k].get()) for k in ["fx", "fy", "fz"]),
                )
            )
            self.case = SolidCase(
                mesh=self.mesh,
                material=Material(
                    young_modulus_pa=float(v["E"].get()),
                    poisson_ratio=float(v["nu"].get()),
                ),
                supports=[
                    SolidSupport(node=i)
                    for i in self.mesh.region_nodes(v["support"].get())
                ],
                surface_loads=[load],
            )
            self.loaded = None
            self.status.set(
                "3D model ready; fixed face "
                + v["support"].get()
                + ", loaded face "
                + v["load"].get()
            )
            self._show(
                f"{len(self.case.supports)} supported nodes\nSurface load: {load}\n\nSolve, save the model, or add nodal forces. Face setup replaces the previous supports and loads."
            )
        except Exception as exc:
            self._error(exc)

    def tension_setup(self):
        try:
            if self.mesh is None:
                raise ValueError(
                    "Generate a box or cylinder with xmin/xmax faces first."
                )
            self.case = solid_preset(self.mesh, "tension", 1000.0)
            self.values["E"].set(str(self.case.material.young_modulus_pa))
            self.values["nu"].set(str(self.case.material.poisson_ratio))
            self.loaded = None
            self.status.set(
                "Tension benchmark ready: 1000 N axial traction; transverse Poisson contraction is free."
            )
        except Exception as exc:
            self._error(exc)

    def add_force(self):
        try:
            if self.case is None:
                raise ValueError("Apply the face setup first.")
            data = self.case.model_dump()
            data["forces"].append(
                {
                    "node": int(self.values["node"].get()),
                    "force_n": [
                        float(self.values[k].get()) for k in ["fx", "fy", "fz"]
                    ],
                }
            )
            self.case = SolidCase.model_validate(data)
            self.loaded = None
            self.status.set(f"{len(self.case.forces)} nodal forces in model.")
        except Exception as exc:
            self._error(exc)

    def solve(self):
        try:
            if self.case is None:
                raise ValueError("Apply a support/load setup first.")
            self._start(
                "solve",
                self.case.model_copy(deep=True),
                executable=self.values["executable"].get() or None,
            )
        except Exception as exc:
            self._error(exc)

    def study(self):
        try:
            self._start(
                "study",
                self.geometry_request(),
                mode="cantilever",
                force_n=-100.0,
                step_file=self.values["step"].get() or None,
                executable=self.values["executable"].get() or None,
            )
        except Exception as exc:
            self._error(exc)

    def _poll(self):
        try:
            action, path, value, error = self.messages.get_nowait()
            self.busy = False
            for w in self.controls:
                w.configure(
                    state="readonly" if isinstance(w, ttk.Combobox) else "normal"
                )
            if error:
                self.status.set("Failed; diagnostic files retained.")
                self._error(error)
            elif action == "mesh":
                self._mesh_ready(value, path)
            elif action == "study":
                self.status.set(f'Study: {value["stop_reason"]} · {path}')
                self._show(
                    "\n".join(
                        f'Level {v["level"]}: {v["elements"]} elements; end u={v["end_displacement_m"]:.8g} m; change={v["change_relative"]}'
                        for v in value["levels"]
                    )
                    + "\n\n"
                    + "\n".join(value["warnings"])
                )
            else:
                self._load_review(value)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._poll)

    def _load_review(self, loaded):
        self.loaded = loaded
        self.case = loaded["case"]
        self.mesh = self.case.mesh
        r = loaded["result"]
        self.status.set("Physical checks passed · " + str(loaded["directory"]))
        self._show(
            f'Max displacement: {np.linalg.norm(r["displacement_m"],axis=1).max():.8g} m\nMax unaveraged IP von Mises: {np.max(r["ip_von_mises_pa"]):.8g} Pa\nStrain energy: {r["strain_energy_j"]:.8g} J\n\n'
            + "\n".join(f"{k}: {v:.6g}" for k, v in r["checks"].items())
            + "\n\n"
            + "\n".join(r["warnings"])
        )

    def open_case(self):
        p = filedialog.askopenfilename(
            parent=self, filetypes=[("ANVIL solid model", "*.json")]
        )
        if not p:
            return
        try:
            c = SolidCase.model_validate_json(read_utf8_text(p))
            self._mesh_ready(c.mesh)
            self.case = c
            self.values["E"].set(str(c.material.young_modulus_pa))
            self.values["nu"].set(str(c.material.poisson_ratio))
            self.status.set(
                "Opened "
                + c.name
                + "; saved model supports and loads will be used for Solve."
            )
        except Exception as exc:
            self._error(exc)

    def save_case(self):
        if self.case is None:
            return self._error("Apply a support/load setup first.")
        p = filedialog.asksaveasfilename(
            parent=self, defaultextension=".json", initialfile="solid-model.json"
        )
        if p:
            try:
                write_json_record(self.case, p, overwrite=True)
            except Exception as exc:
                self._error(exc)

    def export_input(self):
        if self.case is None:
            return self._error("Apply a support/load setup first.")
        p = filedialog.askdirectory(parent=self, title="CalculiX input export parent")
        if p:
            try:
                from .calculix import export_solid_input

                self.status.set(str(export_solid_input(self.case, p)))
            except Exception as exc:
                self._error(exc)

    def open_run(self):
        p = filedialog.askdirectory(parent=self, title="Saved solid run folder")
        if p:
            try:
                from .solid_archives import read_solid_run

                loaded = read_solid_run(p)
                self._mesh_ready(loaded["case"].mesh)
                self._load_review(loaded)
            except Exception as exc:
                self._error(exc)

    def preview(self):
        try:
            from .solid_viewer import launch_solid_viewer

            if self.mesh is None:
                raise ValueError("Generate or open a mesh first.")
            if self.mesh_folder is None:
                from .engineering_runs import new_run, seal_run

                p = new_run(self.mesh, "runs", "solid-preview")
                write_json_record(self.mesh, p / "mesh.json")
                seal_run(p, {"kind": "solid_preview", "passed": False})
                self.mesh_folder = p
            self.viewer_processes.append(
                launch_solid_viewer(self.mesh_folder, mesh=True)
            )
        except Exception as exc:
            self._error(exc)

    def view(self):
        try:
            if not self.loaded:
                raise ValueError("Solve or open a checked solid run first.")
            from .solid_viewer import launch_solid_viewer

            self.viewer_processes.append(launch_solid_viewer(self.loaded["directory"]))
        except Exception as exc:
            self._error(exc)

    def _export(self, kind):
        if not self.loaded:
            return self._error("Solve or open a checked solid run first.")
        p = (
            filedialog.asksaveasfilename(
                parent=self, defaultextension=".vtu", initialfile="solid-result.vtu"
            )
            if kind == "vtu"
            else filedialog.askdirectory(
                parent=self, title="Export destination outside original run"
            )
        )
        if not p:
            return
        try:
            if kind == "vtu":
                from .solid_viewer import export_solid_vtu

                dest = export_solid_vtu(self.loaded["directory"], p)
            else:
                from .solid_archives import export_solid_csv, copy_solid_run

                dest = (export_solid_csv if kind == "csv" else copy_solid_run)(
                    self.loaded["directory"], p
                )
            self.status.set("Exported " + str(dest))
        except Exception as exc:
            self._error(exc)

    def csv(self):
        self._export("csv")

    def vtu(self):
        self._export("vtu")

    def copy(self):
        self._export("copy")

    def close(self):
        if self.busy:
            return self._error(
                "Wait for the current bounded mesh/solve job to finish before closing."
            )
        self.destroy()
