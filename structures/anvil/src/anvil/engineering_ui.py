"""Desktop engineering workspace sharing the headless native services."""

from pathlib import Path
import json, queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from .background import start_background
from .io import read_utf8_text, write_json_record
from .models import CaseError
from .structural import StructuralCase, render_structural_deck
from .thermal import ThermalCase, solve_thermal, write_elmer_input
from .engineering_runs import (
    solve_structural,
    read_engineering_run,
    copy_engineering_run,
    export_engineering_csv,
    new_run,
)
from .engineering_examples import portal_frame, shell_plate, thermal_plate
from .transfer import PressureSurface, transfer_pressure, transfer_temperature


def engineering_worker(results, request, executable, root, transfer_audit=None):
    """Worker captures only immutable model inputs and a queue; never Tk state."""
    try:
        if isinstance(request, ThermalCase):
            path = solve_thermal(request, root, executable=executable)
        else:
            path = solve_structural(
                request, root, executable=executable, transfer_audit=transfer_audit
            )
        results.put((path, None))
    except Exception as exc:
        results.put((None, exc))


class EngineeringDialog(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("ANVIL · frames, shells and thermal analysis")
        self.geometry("1220x800")
        self.minsize(1050, 700)
        self.busy = False
        self._poll_token = None
        self._destroyed = False
        self.results = queue.Queue()
        self.request = portal_frame()
        self.loaded = None
        self.controls = []
        self.transfer_audit = None
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body,
            text="Linear engineering workspace",
            font=("TkDefaultFont", 16, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            body,
            text="SI units · MYSTRAN 19.0.0 for planar frames / flat shells · ElmerSolver 26.2 for steady heat / plane stress expansion",
        ).pack(anchor="w", pady=5)
        panes = ttk.Panedwindow(body, orient="horizontal")
        panes.pack(fill="both", expand=True)
        editor_host = ttk.Frame(panes, padding=5)
        editor_canvas = tk.Canvas(
            editor_host, width=370, height=650, highlightthickness=0
        )
        editor_scroll = ttk.Scrollbar(
            editor_host, orient="vertical", command=editor_canvas.yview
        )
        editor_canvas.configure(yscrollcommand=editor_scroll.set)
        editor_scroll.pack(side="right", fill="y")
        editor_canvas.pack(side="left", fill="both", expand=True)
        editor = ttk.Frame(editor_canvas)
        editor_window = editor_canvas.create_window((0, 0), window=editor, anchor="nw")
        editor.bind(
            "<Configure>",
            lambda event: editor_canvas.configure(
                scrollregion=editor_canvas.bbox("all")
            ),
        )
        editor_canvas.bind(
            "<Configure>",
            lambda event: editor_canvas.itemconfigure(editor_window, width=event.width),
        )
        review = ttk.Frame(panes, padding=5)
        panes.add(editor_host, weight=0)
        panes.add(review, weight=1)
        self.preset = tk.StringVar(value="Portal frame")
        combo = ttk.Combobox(
            editor,
            textvariable=self.preset,
            values=["Portal frame", "Flat shell", "Conduction", "Thermal expansion"],
            state="readonly",
        )
        combo.pack(fill="x")
        self.controls.append(combo)
        form = ttk.Frame(editor)
        form.pack(fill="x", pady=8)
        self.vars = {}
        fields = [
            ("nx", "Mesh X divisions", "8"),
            ("ny", "Mesh Y divisions", "4"),
            ("pressure", "Shell pressure [Pa]", "100"),
            ("young", "Young modulus [Pa]", "7e10"),
            ("width", "Frame width [m]", ".02"),
            ("height", "Frame height [m]", ".04"),
            ("thickness", "Shell / thermal thickness [m]", ".01"),
            ("conductivity", "Conductivity [W/(m K)]", "205"),
            ("left_temperature", "Left temperature [K]", "293.15"),
            ("right_temperature", "Right temperature [K]", "343.15"),
            ("alpha", "Thermal expansion [1/K]", "23e-6"),
            ("reference", "Reference temperature [K]", "293.15"),
        ]
        for i, (key, label, value) in enumerate(fields):
            self.vars[key] = tk.StringVar(value=value)
            ttk.Label(form, text=label).grid(row=i, column=0, sticky="w", padx=(0, 8))
            entry = ttk.Entry(form, textvariable=self.vars[key], width=17)
            entry.grid(row=i, column=1, pady=2)
            self.controls.append(entry)
        ttk.Label(
            editor,
            text="Preset fields apply when you choose Build model.\nOpen model supports arbitrary validated connectivity,\nloads and boundary assignments.",
            wraplength=360,
        ).pack(anchor="w", pady=5)
        self.executable = tk.StringVar()
        ttk.Label(editor, text="Native executable (blank: environment)").pack(
            anchor="w"
        )
        exe = ttk.Entry(editor, textvariable=self.executable, width=40)
        exe.pack(fill="x")
        self.controls.append(exe)
        buttons = ttk.Frame(editor)
        buttons.pack(fill="x", pady=8)
        actions = [
            ("Build model", self.build),
            ("Open model", self.open_model),
            ("Save model", self.save_model),
            ("Export native input", self.export_input),
            ("Run native solve", self.run),
            ("Open saved run", self.open_run),
            ("Transfer pressure", self.pressure),
            ("Transfer temperature", self.temperature),
            ("Copy saved run", self.copy_run),
            ("Export CSV tables", self.export_csv),
        ]
        for i, (text, command) in enumerate(actions):
            b = ttk.Button(
                buttons, text=text, command=lambda action=command: self.attempt(action)
            )
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=3)
            self.controls.append(b)
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        ttk.Label(
            editor,
            text="Small deformation, linear isotropic materials.\nNo 3D solids, curved shells, contact, plasticity,\ntransients, buckling or two-way preCICE coupling.",
            wraplength=370,
        ).pack(anchor="w", pady=5)
        self.tabs = ttk.Notebook(review)
        self.tabs.pack(fill="both", expand=True)
        summary = ttk.Frame(self.tabs)
        plot = ttk.Frame(self.tabs)
        values = ttk.Frame(self.tabs)
        for panel, label in [
            (summary, "Model and checks"),
            (plot, "Field view"),
            (values, "Native fields"),
        ]:
            self.tabs.add(panel, text=label)
        self.output = tk.Text(summary, wrap="word", state="disabled", width=70)
        self.output.pack(fill="both", expand=True)
        self.raw = tk.Text(values, wrap="none", state="disabled")
        ys = ttk.Scrollbar(values, command=self.raw.yview)
        xs = ttk.Scrollbar(values, orient="horizontal", command=self.raw.xview)
        self.raw.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        self.raw.pack(fill="both", expand=True)
        self.figure = Figure(figsize=(7, 5))
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        NavigationToolbar2Tk(self.canvas, plot).update()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.describe()

    def attempt(self, action):
        if self.busy:
            return
        try:
            action()
        except Exception as exc:
            messagebox.showerror("Engineering workspace", str(exc), parent=self)

    @staticmethod
    def set_text(widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def describe(self):
        c = self.request
        nodes = c.mesh.nodes if isinstance(c, ThermalCase) else c.nodes
        elements = (
            c.mesh.triangles if isinstance(c, ThermalCase) else c.members or c.triangles
        )
        self.set_text(
            self.output,
            f"{c.name}\n{c.kind}\n{len(nodes)} nodes; {len(elements)} elements\nNative solve has not run for this model.\n"
            + (
                "Transfer audit:\n"
                + json.dumps(
                    {
                        k: v
                        for k, v in self.transfer_audit.items()
                        if k
                        not in {
                            "source",
                            "source_request",
                            "source_result",
                            "target_before",
                        }
                    },
                    indent=2,
                )
                if self.transfer_audit
                else ""
            ),
        )
        self.set_text(
            self.raw, "Open or solve a native run to review numerical fields."
        )
        self.redraw()

    def set_model(self, c, audit=None):
        self.request = c
        self.loaded = None
        self.transfer_audit = audit
        self.describe()

    def build(self):
        v = {k: float(x.get()) for k, x in self.vars.items()}
        preset = self.preset.get()
        if preset == "Portal frame":
            c = portal_frame()
            d = c.model_dump()
            for m in d["members"]:
                m["section"] = {"width_m": v["width"], "height_m": v["height"]}
        elif preset == "Flat shell":
            c = shell_plate(
                int(self.vars["nx"].get()), int(self.vars["ny"].get()), v["pressure"]
            )
            d = c.model_dump()
            d["thickness_m"] = v["thickness"]
        else:
            c = thermal_plate(
                int(self.vars["nx"].get()),
                int(self.vars["ny"].get()),
                preset == "Thermal expansion",
            )
            d = c.model_dump()
            d.update(
                conductivity_w_mk=v["conductivity"],
                thickness_m=v["thickness"],
                expansion_per_k=v["alpha"],
                reference_temperature_k=v["reference"],
            )
            d["temperatures"][0]["temperature_k"] = v["left_temperature"]
            d["temperatures"][1]["temperature_k"] = v["right_temperature"]
        d["material"]["young_modulus_pa"] = v["young"]
        self.set_model(type(c).model_validate(d))

    def open_model(self):
        path = filedialog.askopenfilename(
            parent=self, filetypes=[("ANVIL engineering model", "*.json")]
        )
        if path:
            data = json.loads(read_utf8_text(path))
            request = (
                ThermalCase if data.get("kind") == "steady_thermal" else StructuralCase
            ).model_validate(data)
            sidecar = Path(str(path) + ".transfer.json")
            if not sidecar.exists() and Path(path).name == "structure.json":
                sidecar = Path(path).parent / "transfer-audit.json"
            audit = json.loads(read_utf8_text(sidecar)) if sidecar.exists() else None
            if audit:
                from .transfer import validate_transfer_audit

                validate_transfer_audit(audit, request)
            self.set_model(request, audit)

    def save_model(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json")
        if path:
            write_json_record(self.request, path, overwrite=True)
            if self.transfer_audit or Path(str(path) + ".transfer.json").exists():
                Path(str(path) + ".transfer.json").write_text(
                    json.dumps(self.transfer_audit, indent=2) + "\n", encoding="utf-8"
                )

    def export_input(self):
        parent = filedialog.askdirectory(
            parent=self, title="Parent folder for new native input export"
        )
        if not parent:
            return
        folder = new_run(self.request, parent, "engineering-input")
        if isinstance(self.request, ThermalCase):
            write_elmer_input(self.request, folder)
        else:
            (folder / "model.bdf").write_text(
                render_structural_deck(self.request), encoding="ascii"
            )
        messagebox.showinfo(
            "Input export", f"Native solver has not run.\n{folder}", parent=self
        )

    def run(self):
        request = self.request.model_copy(deep=True)
        executable = self.executable.get().strip() or None
        results = self.results
        audit = (
            json.loads(json.dumps(self.transfer_audit)) if self.transfer_audit else None
        )
        self.busy = True
        for widget in self.controls:
            widget.configure(state="disabled")
        self.set_text(
            self.output,
            "Running bounded native analysis. Diagnostics are retained under runs.",
        )
        start_background(
            lambda: engineering_worker(results, request, executable, "runs", audit),
            daemon=False,
        )
        self._poll_token = self.after(100, self.poll)

    def _on_destroy(self, event):
        if event.widget is not self or self._destroyed:
            return
        self._destroyed = True
        if self._poll_token is not None:
            token, self._poll_token = self._poll_token, None
            try:
                self.after_cancel(token)
            except tk.TclError:
                pass

    def poll(self):
        self._poll_token = None
        if self._destroyed:
            return
        try:
            path, error = self.results.get_nowait()
        except queue.Empty:
            self._poll_token = self.after(100, self.poll)
            return
        self.busy = False
        for widget in self.controls:
            widget.configure(state="normal")
        self.controls[0].configure(state="readonly")
        if error:
            self.set_text(self.output, str(error))
            messagebox.showerror("Native engineering solve", str(error), parent=self)
        else:
            self.attempt(lambda: self.load_run(path))

    def open_run(self):
        path = filedialog.askdirectory(
            parent=self, title="Verified structural or thermal run folder"
        )
        if path:
            self.load_run(path)

    def load_run(self, path):
        loaded = read_engineering_run(path)
        self.request = loaded["request"]
        self.loaded = loaded
        self.transfer_audit = loaded.get("transfer_audit")
        report = loaded["report"]
        self.set_text(
            self.output,
            f"VERIFIED SAVED RUN\n{self.request.name}\n{report['backend']} {report['backend_version']}\n{loaded['directory']}\n\n"
            + "\n".join(
                f"{key}: {value:.8g}" for key, value in report["checks"].items()
            )
            + "\n\n"
            + "\n".join(loaded["result"].get("warnings", [])),
        )
        self.set_text(self.raw, json.dumps(loaded["result"], indent=2))
        self.redraw()
        self.tabs.select(0)

    def copy_run(self):
        if self.loaded is None:
            raise CaseError("Open or solve a verified run first.")
        path = filedialog.askdirectory(
            parent=self, title="Parent folder for a portable copy"
        )
        if path:
            messagebox.showinfo(
                "Portable run",
                str(copy_engineering_run(self.loaded["directory"], path)),
                parent=self,
            )

    def export_csv(self):
        if self.loaded is None:
            raise CaseError("Open or solve a verified run first.")
        path = filedialog.askdirectory(
            parent=self, title="Parent folder for CSV tables"
        )
        if path:
            messagebox.showinfo(
                "CSV export",
                str(export_engineering_csv(self.loaded["directory"], path)),
                parent=self,
            )

    def pressure(self):
        if not isinstance(self.request, StructuralCase):
            raise CaseError("Build or open a shell target first.")
        path = filedialog.askopenfilename(
            parent=self, filetypes=[("Pressure surface", "*.json")]
        )
        if path:
            self.set_model(
                *transfer_pressure(
                    PressureSurface.model_validate_json(read_utf8_text(path)),
                    self.request,
                )
            )

    def temperature(self):
        if not isinstance(self.request, StructuralCase):
            raise CaseError("Build or open a frame target first.")
        path = filedialog.askdirectory(
            parent=self, title="Verified Elmer thermal run folder"
        )
        if path:
            self.set_model(*transfer_temperature(path, self.request))

    def redraw(self):
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        c = self.request
        r = self.loaded["result"] if self.loaded else None
        xy = np.array(c.mesh.nodes if isinstance(c, ThermalCase) else c.nodes)
        if isinstance(c, StructuralCase) and c.kind == "frame2d":
            for m in c.members:
                ids = list(m.nodes)
                ax.plot(*xy[ids].T, color="#64748b")
                if r:
                    deformed = xy + np.array(r["displacement_6dof"])[:, :2] * 100
                    ax.plot(*deformed[ids].T, color="#e56b2f")
            ax.set_title(
                "Native deformation ×100 (straight segments)"
                if r
                else "Frame connectivity"
            )
        else:
            triangles = c.mesh.triangles if isinstance(c, ThermalCase) else c.triangles
            if r:
                field = (
                    np.array(r["temperature_k"])
                    if isinstance(c, ThermalCase)
                    else np.array(r["displacement_6dof"])[:, 2]
                )
                artist = ax.tripcolor(
                    xy[:, 0],
                    xy[:, 1],
                    triangles,
                    field,
                    shading="gouraud",
                    cmap="viridis",
                )
                self.figure.colorbar(
                    artist,
                    ax=ax,
                    label=(
                        "Temperature [K]"
                        if isinstance(c, ThermalCase)
                        else "Native uz [m]"
                    ),
                )
            else:
                ax.triplot(
                    xy[:, 0], xy[:, 1], triangles, color="#64748b", linewidth=0.6
                )
        ax.set_aspect("equal")
        ax.set_xlabel("X [m]")
        ax.set_ylabel("Y [m]")
        self.figure.tight_layout()
        self.canvas.draw_idle()

    def close(self):
        if self.busy:
            messagebox.showinfo(
                "Native analysis", "Wait for the bounded job to finish.", parent=self
            )
        else:
            self.destroy()
