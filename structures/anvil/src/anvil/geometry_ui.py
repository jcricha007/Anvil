"""Geometry recipe editor; native meshing runs outside the Tk event loop."""
from pathlib import Path
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .background import start_background
from .geometry import GeometryRequest, generate_geometry_mesh, geometry_setup
from .io import read_utf8_text, write_json_record


class GeometryDialog(tk.Toplevel):
    def __init__(self, master, *, on_generated):
        super().__init__(master)
        self.title('Generate geometry · Gmsh')
        self.transient(master.winfo_toplevel())
        self.on_generated = on_generated
        self.busy = False
        self.results = queue.Queue()
        self.recipe = GeometryRequest()
        self.vars, self.widgets = {}, {}
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text='SI geometry → named TRI3 mesh', font=('TkDefaultFont', 12, 'bold')).pack(anchor='w')
        ttk.Label(body, text='Requires the optional gmsh extra (4.15.2).\nDimensions are metres; forces are newtons.').pack(anchor='w', pady=6)
        fields = ttk.Frame(body)
        fields.pack(fill='x')
        defaults = self.recipe.model_dump()
        labels = [('name', 'Project name'), ('shape', 'Shape'), ('length_m', 'Length [m]'),
                  ('height_m', 'Height [m]'), ('mesh_size_m', 'Target mesh size [m]'),
                  ('hole_radius_m', 'Hole radius [m]'), ('hole_center_x_m', 'Hole centre X [m]'),
                  ('hole_center_y_m', 'Hole centre Y [m]'), ('leg_width_m', 'Leg width [m]'),
                  ('fillet_radius_m', 'Inside fillet radius [m]'), ('preset', 'Supports / load'), ('force', 'Total end force [N]')]
        for row, (key, label) in enumerate(labels):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky='w', padx=(0, 12), pady=3)
            self.vars[key] = tk.StringVar(value=str(defaults.get(key, 'cantilever' if key == 'preset' else '-100')))
            values = ['plate_hole', 'filleted_l_bracket'] if key == 'shape' else ['cantilever', 'tension', 'recipe setup'] if key == 'preset' else None
            widget = ttk.Combobox(fields, textvariable=self.vars[key], values=values, state='readonly') if values else ttk.Entry(fields, textvariable=self.vars[key])
            widget.grid(row=row, column=1, sticky='ew', pady=3)
            self.widgets[key] = widget
        fields.columnconfigure(1, weight=1)
        self.widgets['shape'].bind('<<ComboboxSelected>>', lambda _: self.refresh())
        self.widgets['preset'].bind('<<ComboboxSelected>>', lambda _: self.refresh())
        ttk.Label(body, text='Tension: left ux + origin uy; end Fx.\nCantilever: left clamp; end Fy. Recipe setup retains saved assignments.\nCurves use straight triangle edges. Remesh the recipe at a smaller\nsize to refine curved geometry; midpoint refinement preserves chords.', wraplength=490).pack(anchor='w', pady=8)
        buttons = ttk.Frame(body)
        buttons.pack(fill='x')
        self.open_button = ttk.Button(buttons, text='Open recipe', command=self.open_recipe)
        self.open_button.pack(side='left')
        self.save_button = ttk.Button(buttons, text='Save recipe', command=self.save_recipe)
        self.save_button.pack(side='left', padx=6)
        self.generate_button = ttk.Button(body, text='Generate and load mesh project', command=self.generate)
        self.generate_button.pack(fill='x', pady=8)
        self.status = tk.StringVar(value='Existing mesh is retained until generation succeeds.')
        ttk.Label(body, textvariable=self.status, wraplength=490).pack(anchor='w')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()
        self.grab_set()

    def refresh(self):
        hole = self.vars['shape'].get() == 'plate_hole'
        for key, widget in self.widgets.items():
            relevant = not (key.startswith('hole_') and not hole or key in {'leg_width_m', 'fillet_radius_m'} and hole)
            if key == 'force' and self.vars['preset'].get() == 'recipe setup':
                relevant = False
            widget.configure(state='disabled' if self.busy or not relevant else 'readonly' if key in {'shape', 'preset'} else 'normal')
        for widget in (self.open_button, self.save_button, self.generate_button):
            widget.configure(state='disabled' if self.busy else 'normal')

    def request(self):
        data = self.recipe.model_dump()
        for key in GeometryRequest.model_fields:
            if key in self.vars:
                data[key] = self.vars[key].get() if key in {'name', 'shape'} else float(self.vars[key].get())
        if self.vars['preset'].get() != 'recipe setup':
            setup = geometry_setup(self.vars['preset'].get(), float(self.vars['force'].get()))
            setup.material = self.recipe.setup.material
            setup.thickness_m = self.recipe.setup.thickness_m
            data['setup'] = setup.model_dump()
        return GeometryRequest.model_validate(data)

    def open_recipe(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[('ANVIL geometry recipe', '*.json')])
        if path:
            try:
                recipe = GeometryRequest.model_validate_json(read_utf8_text(path))
                for key in GeometryRequest.model_fields:
                    if key in self.vars:
                        self.vars[key].set(str(getattr(recipe, key)))
                self.recipe = recipe
                self.vars['preset'].set('recipe setup')
                self.refresh()
            except Exception as exc:
                messagebox.showerror('Geometry recipe', str(exc), parent=self)

    def save_recipe(self):
        try:
            recipe = self.request()
            path = filedialog.asksaveasfilename(parent=self, defaultextension='.json')
            if path:
                write_json_record(recipe, path, overwrite=True)
        except Exception as exc:
            messagebox.showerror('Geometry recipe', str(exc), parent=self)

    def generate(self):
        if self.busy:
            return
        try:
            request = self.request()
        except Exception as exc:
            messagebox.showerror('Geometry recipe', str(exc), parent=self)
            return
        self.busy = True
        self.refresh()
        self.status.set('Meshing… please wait. Timeout: 120 seconds. Diagnostics are saved under runs.')
        results = self.results
        def work():
            try:
                results.put((generate_geometry_mesh(request, Path('runs')), None))
            except Exception as exc:
                results.put((None, exc))
        start_background(work)
        self.after(100, self.poll)

    def poll(self):
        try:
            generated, error = self.results.get_nowait()
        except queue.Empty:
            self.after(100, self.poll)
            return
        self.busy = False
        self.refresh()
        if error:
            self.status.set(str(error))
            messagebox.showerror('Geometry generation', str(error), parent=self)
            return
        try:
            self.on_generated(generated.project)
        except Exception as exc:
            self.status.set(f'Mesh saved in {generated.directory}')
            messagebox.showerror('Load generated project', str(exc), parent=self)
            return
        messagebox.showinfo('Geometry generated', f'Mesh project loaded. Review Conditions, then Build analysis case.\n\nSaved recipe, mesh and diagnostics:\n{generated.directory}', parent=self)
        self.destroy()

    def close(self):
        if self.busy:
            self.status.set('Meshing is running; this window can close when the bounded worker finishes.')
        else:
            self.destroy()
