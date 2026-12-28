"""Desktop mesh project editor; compilation stays in the UI-independent API."""

from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from .gmsh_import import UNIT_SCALE
from .documents import read_mesh_document
from .mesh import select_coordinate_region, write_mesh
from .regions import MeshProject, RegionSetup, build_region_case, write_mesh_project


class MeshPanel(ttk.Frame):
    def __init__(self, master, *, on_preview, on_build):
        super().__init__(master, padding=8)
        self.on_preview, self.on_build = on_preview, on_build
        self.mesh = None
        self._picker_directory = ""
        self.setup = RegionSetup()
        self.vars = {}
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True)
        source, regions, conditions = [ttk.Frame(tabs, padding=8) for _ in range(3)]
        for panel, name in zip((source, regions, conditions), ("Import", "Regions", "Conditions")):
            tabs.add(panel, text=name)
        ttk.Label(source, text="Linear TRI3 · plane stress", font=(tkfont.nametofont("TkDefaultFont").actual("family"), 12, "bold")).pack(anchor="w")
        ttk.Label(source, text="Gmsh MSH 2.2 ASCII only. Choose source\nunits before importing. Saved JSON uses SI.").pack(anchor="w", pady=8)
        self._field(source, "units", "Source mesh units", "", list(UNIT_SCALE))
        for label, command in (("Generate geometry (Gmsh)", self.geometry_dialog),
                               ("Import mesh / project (.msh / .json)", self.import_dialog),
                               ("Open mesh project", self.open_dialog), ("Save SI mesh", self.save_mesh),
                               ("Save mesh project", self.save_project), ("Preview mesh → replace current case", self.preview)):
            ttk.Button(source, text=label, command=command).pack(fill="x", pady=3)
        self._field(source, "name", "Project name", "Imported mesh analysis")
        self._field(source, "young", "Young's modulus [Pa]", "7e10")
        self._field(source, "nu", "Poisson ratio", "0.33")
        self._field(source, "thickness", "Thickness [m]", "0.005")
        self.caption = tk.StringVar(value="No imported mesh.")
        ttk.Label(source, textvariable=self.caption, wraplength=340).pack(anchor="w", pady=10)
        ttk.Label(regions, text="Physical groups are imported automatically.\nAdd node / boundary-edge groups by coordinate.\nAll coordinates below use metres.").pack(anchor="w", pady=8)
        for key, label, value, options in (("region_name", "New region name", "", None),
                ("region_kind", "Members", "edges", ["nodes", "edges"]),
                ("axis", "Coordinate axis", "x", ["x", "y"]),
                ("value", "Coordinate [m]", "0", None), ("tol", "Selection tolerance [m]", "1e-9", None)):
            self._field(regions, key, label, value, options)
        ttk.Button(regions, text="Add coordinate region", command=self.add_region).pack(fill="x", pady=8)
        self.groups = ttk.Treeview(regions, columns=("kind", "name", "count"), show="headings", height=7)
        for key, label, width in (("kind", "Kind", 65), ("name", "Name", 160), ("count", "Count", 55)):
            self.groups.heading(key, text=label)
            self.groups.column(key, width=width, stretch=key == "name")
        self.groups.pack(fill="both", expand=True)
        ttk.Button(regions, text="Preview selected region → replace case", command=self.preview_selected).pack(fill="x", pady=8)
        self.support_combo = self._field(conditions, "support", "Support region (kind: name)", "", [])
        flags = ttk.Frame(conditions)
        flags.pack(fill="x")
        self.ux, self.uy = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        ttk.Checkbutton(flags, text="Fix ux", variable=self.ux).pack(side="left")
        ttk.Checkbutton(flags, text="Fix uy", variable=self.uy).pack(side="left")
        ttk.Button(conditions, text="Add support", command=self.add_support).pack(fill="x", pady=5)
        load_type = self._field(conditions, "load_type", "Load type (global X / Y components)", "Edge total force [N]",
                               ["Edge total force [N]", "Edge traction [Pa]", "Nodal force [N/node]"])
        load_type.bind("<<ComboboxSelected>>", lambda _: self._load_choices())
        self.load_combo = self._field(conditions, "load", "Load region", "", [])
        self._field(conditions, "fx", "X component", "0")
        self._field(conditions, "fy", "Y component", "-100")
        ttk.Button(conditions, text="Add load", command=self.add_load).pack(fill="x", pady=5)
        self.assignments = ttk.Treeview(conditions, columns=("name", "details"), show="headings", height=5)
        self.assignments.heading("name", text="Assignment")
        self.assignments.heading("details", text="Region / components")
        self.assignments.column("name", width=100, stretch=False)
        self.assignments.column("details", width=225)
        self.assignments.pack(fill="both", expand=True)
        ttk.Button(conditions, text="Remove selected assignment", command=self.remove_assignment).pack(fill="x", pady=5)
        ttk.Button(self, text="Build analysis case → replace current case", command=self.build).pack(fill="x", pady=8)
        ttk.Label(self, text="Builder changes apply when you build a new case.\nSave the project to retain groups and assignments.", wraplength=350).pack(anchor="w")

    def _field(self, parent, key, label, default, values=None):
        ttk.Label(parent, text=label).pack(anchor="w", pady=(5, 0))
        var = self.vars[key] = tk.StringVar(value=default)
        widget = ttk.Entry(parent, textvariable=var) if values is None else ttk.Combobox(parent, textvariable=var, values=values, state="readonly")
        widget.pack(fill="x", pady=(2, 3))
        return widget

    def _try(self, action):
        try:
            return action()
        except Exception as exc:
            messagebox.showerror("Mesh project", str(exc), parent=self)

    def project(self):
        if self.mesh is None:
            raise ValueError("Import a mesh or open a mesh project first.")
        data = self.setup.model_dump()
        data.update(material={"name": self.setup.material.name, "young_modulus_pa": float(self.vars["young"].get()), "poisson_ratio": float(self.vars["nu"].get())},
                    thickness_m=float(self.vars["thickness"].get()))
        return MeshProject(name=self.vars["name"].get(), mesh=self.mesh, setup=RegionSetup.model_validate(data))

    def load_project(self, project, *, preview=True):
        project = MeshProject.model_validate(project.model_dump())
        self.mesh, self.setup = project.mesh, project.setup
        for key, value in (("name", project.name), ("young", self.setup.material.young_modulus_pa),
                           ("nu", self.setup.material.poisson_ratio), ("thickness", self.setup.thickness_m)):
            self.vars[key].set(str(value))
        self.refresh()
        if preview:
            self.on_preview(self.mesh)

    def import_path(self, path):
        self.load_project(read_mesh_document(path, source_units=self.vars["units"].get()))

    def geometry_dialog(self):
        from .geometry_ui import GeometryDialog
        GeometryDialog(self, on_generated=lambda project: self.load_project(project))

    def _remember_path(self, path):
        self._picker_directory = str(Path(path).absolute().parent)

    def _pick_source(self, **options):
        path = filedialog.askopenfilename(parent=self, initialdir=self._picker_directory, **options)
        if path:
            def action():
                self.import_path(path)
                self._remember_path(path)
            self._try(action)

    def import_dialog(self):
        self._pick_source(title="Import mesh or project",
                          filetypes=[("Gmsh mesh", "*.msh"), ("ANVIL mesh / project", "*.json")])

    def open_dialog(self):
        self._pick_source(title="Open ANVIL mesh project",
                          filetypes=[("ANVIL mesh project", "*.json")])

    def save_mesh(self):
        def action():
            if self.mesh is None:
                raise ValueError("Import a mesh first.")
            path = filedialog.asksaveasfilename(parent=self, initialdir=self._picker_directory,
                                                defaultextension=".json",
                                                filetypes=[("ANVIL JSON document", "*.json")])
            if path:
                write_mesh(self.mesh, path, overwrite=True)
                self._remember_path(path)
        self._try(action)

    def save_project(self):
        def action():
            project = self.project()
            path = filedialog.asksaveasfilename(parent=self, initialdir=self._picker_directory,
                                                defaultextension=".json",
                                                filetypes=[("ANVIL JSON document", "*.json")])
            if path:
                write_mesh_project(project, path, overwrite=True)
                self._remember_path(path)
        self._try(action)

    def preview(self):
        self._try(lambda: self.on_preview(self.project().mesh))

    def preview_selected(self):
        def action():
            selected = self.groups.selection()
            if not selected:
                raise ValueError("Select a named region first.")
            kind, name, _ = self.groups.item(selected[0], "values")
            self.on_preview(self.project().mesh, kind, name)
        self._try(action)

    def add_region(self):
        def action():
            if self.mesh is None:
                raise ValueError("Import a mesh first.")
            self.mesh = select_coordinate_region(self.mesh, name=self.vars["region_name"].get(),
                kind=self.vars["region_kind"].get(), axis=self.vars["axis"].get(),
                value_m=float(self.vars["value"].get()), tolerance_m=float(self.vars["tol"].get()))
            self.refresh()
        self._try(action)

    def _next_name(self, prefix):
        used = {a.name for key in ("supports", "edge_forces", "edge_tractions", "point_forces") for a in getattr(self.setup, key)}
        i = 1
        while f"{prefix} {i}" in used:
            i += 1
        return f"{prefix} {i}"

    def _append(self, key, item):
        data = self.project().setup.model_dump()
        data[key].append(item)
        candidate = MeshProject(name=self.vars["name"].get(), mesh=self.mesh, setup=RegionSetup.model_validate(data))
        self.setup = candidate.setup
        self.refresh()

    def add_support(self):
        def action():
            kind, name = self.vars["support"].get().split(": ", 1)
            self._append("supports", dict(name=self._next_name("Support"), region_kind=kind, region=name,
                                         ux=self.ux.get(), uy=self.uy.get()))
        self._try(action)

    def add_load(self):
        def action():
            kind = self.vars["load_type"].get()
            fx, fy = float(self.vars["fx"].get()), float(self.vars["fy"].get())
            key, components = ("edge_forces", dict(total_fx_n=fx, total_fy_n=fy)) if kind == "Edge total force [N]" else (
                ("edge_tractions", dict(tx_pa=fx, ty_pa=fy)) if kind == "Edge traction [Pa]" else
                ("point_forces", dict(fx_n_per_node=fx, fy_n_per_node=fy)))
            self._append(key, dict(name=self._next_name("Load"), region=self.vars["load"].get(), **components))
        self._try(action)

    def remove_assignment(self):
        def action():
            selected = self.assignments.selection()
            if not selected:
                return
            key, index = selected[0].split(":")
            data = self.setup.model_dump()
            del data[key][int(index)]
            self.setup = RegionSetup.model_validate(data)
            self.refresh()
        self._try(action)

    def build(self):
        def action():
            project = self.project()
            self.on_build(project, build_region_case(project))
        self._try(action)

    def _load_choices(self):
        names = list(self.mesh.node_regions if self.vars["load_type"].get() == "Nodal force [N/node]" else self.mesh.edge_regions) if self.mesh else []
        self.load_combo.configure(values=names)
        if self.vars["load"].get() not in names:
            self.vars["load"].set(names[0] if names else "")

    def refresh(self):
        self.groups.delete(*self.groups.get_children())
        supports = []
        for kind, regions in (("nodes", self.mesh.node_regions), ("edges", self.mesh.edge_regions), ("elements", self.mesh.element_regions)):
            for name, members in regions.items():
                self.groups.insert("", "end", values=(kind, name, len(members)))
                if kind != "elements":
                    supports.append(f"{kind}: {name}")
        self.support_combo.configure(values=supports)
        if self.vars["support"].get() not in supports:
            self.vars["support"].set(supports[0] if supports else "")
        self._load_choices()
        self.assignments.delete(*self.assignments.get_children())
        for key in ("supports", "edge_forces", "edge_tractions", "point_forces"):
            for i, item in enumerate(getattr(self.setup, key)):
                components = ", ".join(f"{k}={v}" for k, v in item.model_dump().items() if k not in {"name", "region", "region_kind"})
                self.assignments.insert("", "end", iid=f"{key}:{i}", values=(item.name, f"{item.region}: {components}"))
        source = self.mesh.source
        self.caption.set(f"{len(self.mesh.nodes)} nodes · {len(self.mesh.triangles)} TRI3\n" +
                         (f"Source: {source.file_name} [{source.coordinate_units}]\n{source.reoriented_triangles} triangles reoriented" if source else "SI mesh document"))
