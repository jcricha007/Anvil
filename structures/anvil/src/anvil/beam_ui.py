"""Separate beam benchmark editor and solver-free native result review."""
from pathlib import Path
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .background import start_background
from .beam_archives import read_beam_run, export_beam_run, export_beam_csv, export_beam_elements_csv
from .beam_plotting import draw_beam_run
from .beams import BeamCantilever, beam_reference
from .io import read_utf8_text, write_json_record
from .mystran_beams import check_mystran_beam, export_beam


class BeamDialog(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title('ANVIL · beam benchmark and review')
        self.transient(master.winfo_toplevel())
        self.geometry('1180x700'); self.minsize(980, 640)
        self.busy = False
        self._restoring_recipe = False
        self.results = queue.Queue()
        self.vars, self.controls, self.review_buttons = {}, [], []
        self.recipe, self.loaded = BeamCantilever(), None
        body = ttk.Frame(self, padding=12); body.pack(fill='both', expand=True)
        panels = ttk.Panedwindow(body, orient='horizontal'); panels.pack(fill='both', expand=True)
        editor, review = ttk.Frame(panels), ttk.Frame(panels)
        panels.add(editor, weight=0); panels.add(review, weight=1)
        ttk.Label(editor, text='Straight cantilever · rectangular section', font=(tkfont.nametofont('TkDefaultFont').actual('family'), 12, 'bold')).pack(anchor='w')
        ttk.Label(editor, text='Local X: beam axis; local Y: in-plane normal.\nRoot clamped. Tip loads. SI units; rotations in radians.').pack(anchor='w', pady=6)
        form = ttk.Frame(editor); form.pack(fill='x')
        labels = [('name', 'Name'), ('length_m', 'Length [m]'), ('elements', 'CBAR elements (2 to 200)'),
                  ('angle_deg', 'Beam angle [deg]'), ('young_modulus_pa', 'Young modulus [Pa]'),
                  ('poisson_ratio', 'Poisson ratio'), ('width_m', 'Width, local Z [m]'), ('height_m', 'Height, local Y [m]'),
                  ('shear_factor', 'Shear factor (0: Euler-Bernoulli)'), ('axial_force_n', 'Tip axial force [N]'),
                  ('transverse_force_n', 'Tip transverse force [N]'), ('end_moment_nm', 'Tip moment, +Z [N·m]')]
        for row, (key, label) in enumerate(labels):
            value = getattr(self.recipe.section, key) if key in {'width_m', 'height_m'} else getattr(self.recipe, key)
            self.vars[key] = tk.StringVar(value=str(value))
            ttk.Label(form, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=2)
            entry = ttk.Entry(form, textvariable=self.vars[key], width=18); entry.grid(row=row, column=1, sticky='ew', pady=2)
            self.controls.append(entry)
        form.columnconfigure(1, weight=1)
        self.vars['executable'] = tk.StringVar()
        ttk.Label(form, text='MYSTRAN executable (blank: environment)').grid(row=len(labels), column=0, sticky='w')
        entry = ttk.Entry(form, textvariable=self.vars['executable'], width=18); entry.grid(row=len(labels), column=1, sticky='ew')
        self.controls.append(entry)
        self.include_elements = tk.BooleanVar(value=True)
        element_toggle=ttk.Checkbutton(editor,text='Recover section forces and normal stress',variable=self.include_elements)
        element_toggle.pack(anchor='w'); self.controls.append(element_toggle)
        buttons = ttk.Frame(editor); buttons.pack(fill='x', pady=8)
        actions = [('Open beam', self.open_recipe), ('Save beam', self.save_recipe), ('Reference', self.reference),
                   ('Export deck', self.export), ('Run MYSTRAN check', self.run), ('Open beam run', self.open_run),
                   ('Save portable run', self.save_run), ('Export node CSV', self.export_csv), ('Export section CSV', self.export_elements)]
        for i, (label, command) in enumerate(actions):
            button = ttk.Button(buttons, text=label, command=command)
            button.grid(row=i//2, column=i%2, sticky='ew', padx=2, pady=3)
            self.controls.append(button)
            if i >= 6:
                self.review_buttons.append(button)
        buttons.columnconfigure(0, weight=1); buttons.columnconfigure(1, weight=1)
        ttk.Label(editor, text='Node IDs start at 0; native GRID = node + 1.\nReview opens saved results without a solver.\nSection normal stress; no torsion or buckling.', wraplength=425).pack(anchor='w')
        self.tabs = ttk.Notebook(review); self.tabs.pack(fill='both', expand=True)
        summary, nodes, plot = [ttk.Frame(self.tabs, padding=6) for _ in range(3)]
        for panel, label in [(summary, 'Summary'), (nodes, 'Native nodal values'), (plot, 'Beam view')]:
            self.tabs.add(panel, text=label)
        elements=ttk.Frame(self.tabs,padding=6);self.tabs.add(elements,text='Section results')
        self.element_output=tk.Text(elements,wrap='none',state='disabled');self.element_output.pack(fill='both',expand=True)
        self.output = tk.Text(summary, width=68, height=28, wrap='word', state='disabled')
        scrollbar = ttk.Scrollbar(summary, command=self.output.yview)
        self.output.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y'); self.output.pack(fill='both', expand=True)
        columns = ['node', 'x', 'y', 'ux', 'uy', 'rz', 'fx', 'fy', 'mz']
        labels = ['Node', 'X [m]', 'Y [m]', 'ux [m]', 'uy [m]', 'rz [rad]', 'Rx [N]', 'Ry [N]', 'Rz [N·m]']
        self.table = ttk.Treeview(nodes, columns=columns, show='headings', height=18)
        for key, label in zip(columns, labels):
            self.table.heading(key, text=label); self.table.column(key, width=95, stretch=False)
        vertical = ttk.Scrollbar(nodes, orient='vertical', command=self.table.yview)
        horizontal = ttk.Scrollbar(nodes, orient='horizontal', command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side='right', fill='y'); horizontal.pack(side='bottom', fill='x'); self.table.pack(fill='both', expand=True)
        controls = ttk.Frame(plot); controls.pack(fill='x')
        ttk.Label(controls, text='Deformation scale').pack(side='left')
        self.scale = tk.StringVar(value='100')
        ttk.Entry(controls, textvariable=self.scale, width=12).pack(side='left', padx=5)
        ttk.Button(controls, text='Update view', command=lambda: self.attempt(self.redraw)).pack(side='left')
        ttk.Label(plot, text='Straight segments join native grids; no beam shape interpolation.', wraplength=600).pack(anchor='w')
        self.figure = Figure(figsize=(6, 4), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=plot)
        self.canvas.get_tk_widget().pack(fill='both', expand=True)
        NavigationToolbar2Tk(self.canvas, plot).update()
        self.show('Experimental native nodal benchmark. Reference computes closed-form values only.\n'
                  'Run MYSTRAN check verifies native displacements, rotations and reactions.\n'
                  'Open beam run verifies a saved passing check without a solver.\n'
                  'This dialog retains the main workbench case and result.')
        self.protocol('WM_DELETE_WINDOW', self.close)
        for var in self.vars.values():
            var.trace_add('write', self.inputs_changed)
        self.sync_controls()

    def sync_controls(self):
        for widget in self.controls:
            widget.configure(state='disabled' if self.busy else 'normal')
        for widget in self.review_buttons:
            widget.configure(state='normal' if self.loaded is not None and not self.busy else 'disabled')

    def clear_review(self):
        self.loaded = None
        self.table.delete(*self.table.get_children())
        self.element_output.configure(state='normal');self.element_output.delete('1.0','end');self.element_output.configure(state='disabled')
        self.figure.clear(); self.canvas.draw_idle()
        self.sync_controls()

    def inputs_changed(self, *_):
        if not self.busy and not self._restoring_recipe:
            self.clear_review()
            self.show('Inputs changed. Compute a new reference or rerun the native benchmark.')

    def request(self):
        data = self.recipe.model_dump()
        for key in self.vars:
            if key in {'width_m', 'height_m'}:
                data['section'][key] = float(self.vars[key].get())
            elif key != 'executable':
                data[key] = self.vars[key].get() if key == 'name' else int(self.vars[key].get()) if key == 'elements' else float(self.vars[key].get())
        return BeamCantilever.model_validate(data)

    def set_recipe(self, recipe):
        # Tcl write traces fire synchronously for every field, including
        # unchanged values. Replace the review only after the form is coherent.
        self._restoring_recipe = True
        try:
            for key in self.vars:
                if key != 'executable':
                    value = getattr(recipe.section, key) if key in {'width_m', 'height_m'} else getattr(recipe, key)
                    self.vars[key].set(str(value))
            self.recipe = recipe
        finally:
            self._restoring_recipe = False
        self.inputs_changed()

    def show(self, text):
        self.output.configure(state='normal'); self.output.delete('1.0', 'end')
        self.output.insert('1.0', text); self.output.configure(state='disabled')

    def attempt(self, action):
        try:
            return action()
        except Exception as exc:
            messagebox.showerror('Beam benchmark', str(exc), parent=self)

    def open_recipe(self):
        def action():
            path = filedialog.askopenfilename(parent=self, filetypes=[('ANVIL beam recipe', '*.json')])
            if path:
                recipe = BeamCantilever.model_validate_json(read_utf8_text(path))
                self.set_recipe(recipe)
                self.show('Beam recipe loaded. Compute reference or run the native benchmark.')
        self.attempt(action)

    def save_recipe(self):
        def action():
            request = self.request()
            path = filedialog.asksaveasfilename(parent=self, defaultextension='.json')
            if path:
                write_json_record(request, path, overwrite=True)
        self.attempt(action)

    def reference(self):
        def action():
            ref = beam_reference(self.request()); u = ref['displacement_6dof'][-1]
            self.clear_review(); self.tabs.select(0)
            self.show(f"CLOSED-FORM REFERENCE ONLY · {ref['theory']}\n"
                      f"Tip ux: {u[0]:.9g} m\nTip uy: {u[1]:.9g} m\nTip rz: {u[5]:.9g} rad\n"
                      f"Strain energy: {ref['strain_energy_j']:.9g} J\n"
                      f"Area: {ref['section']['area_m2']:.9g} m²\nIn-plane inertia: {ref['section']['bending_inertia_m4']:.9g} m⁴\n"
                      'Native solver has not run.')
        self.attempt(action)

    def export(self):
        self.attempt(lambda: self.show(f'Export only; native solver not run.\nSaved to:\n{export_beam(self.request(), Path("runs"), include_elements=self.include_elements.get())}'))

    def open_run(self):
        path = filedialog.askdirectory(parent=self, title='Select a passing beam-check or portable beam-run folder')
        if path:
            self.attempt(lambda: self.load_run(path))

    def load_run(self, path):
        loaded = read_beam_run(path)  # Verify before replacing the displayed review.
        self.set_recipe(loaded.beam)
        self.loaded = loaded
        self.element_output.configure(state='normal')
        if loaded.elements:
            text='Local member force columns: '+', '.join(loaded.elements['force_columns'])+'\nCombined normal stress includes axial plus bending. Pa at C,D,E,F.\n'
            for i,(f,s) in enumerate(zip(loaded.elements['engineering_forces'],loaded.elements['normal_stress_pa'])):text+=f'Element {i}: forces={f}\n  end A stress={s[0]}\n  end B stress={s[1]}\n'
        else:text='This saved run contains nodal results only.'
        self.element_output.insert('1.0',text);self.element_output.configure(state='disabled')
        for i, (xy, u, r) in enumerate(zip(loaded.beam.nodes_m(), loaded.nodal.displacement_6dof, loaded.nodal.spc_force_6dof)):
            self.table.insert('', 'end', values=[i, *(f'{v:.9g}' for v in [*xy, u[0], u[1], u[5], r[0], r[1], r[5]])])
        report = loaded.report; u = loaded.nodal.displacement_6dof[-1]
        self.show(f"VERIFIED SAVED BEAM RUN · MYSTRAN {report['native_version']}\n"
                  f"{loaded.beam.name}\nApplication: {report['application_version']}\n"
                  f"Tip ux={u[0]:.9g} m, uy={u[1]:.9g} m, rz={u[5]:.9g} rad\n"
                  f"External work: {report['external_work_energy_j']:.9g} J\n\n"
                  +'\n'.join(f'{key}: {value:.6g}' for key, value in report['checks'].items())
                  +f'\n\nSource: {loaded.directory}\nNative benchmark passed. Section results are available when requested.')
        self.sync_controls(); self.redraw(); self.tabs.select(0)

    def redraw(self):
        if self.loaded is None:
            return
        draw_beam_run(self.figure, self.loaded, deformation_scale=float(self.scale.get()))
        self.canvas.draw_idle()

    def save_run(self):
        if self.loaded is None or self.busy:
            return
        path = filedialog.askdirectory(parent=self, title='Select parent folder for a portable beam run')
        if path:
            self.attempt(lambda: messagebox.showinfo('Portable beam run', str(export_beam_run(self.loaded, path)), parent=self))

    def export_csv(self):
        if self.loaded is None or self.busy:
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.csv', filetypes=[('Beam node CSV', '*.csv')])
        if path:
            self.attempt(lambda: export_beam_csv(self.loaded, path, overwrite=True))

    def export_elements(self):
        if self.loaded is None or self.busy:return
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.csv')
        if path:self.attempt(lambda:export_beam_elements_csv(self.loaded,path,overwrite=True))

    def run(self):
        if self.busy:
            return
        def action():
            include_elements=self.include_elements.get()
            request = self.request(); executable = self.vars['executable'].get().strip() or None
            self.clear_review(); self.busy = True; self.sync_controls(); self.tabs.select(0)
            self.show('Running MYSTRAN benchmark…\nTimeout: 120 seconds per solve. Diagnostics are retained under runs.')
            results = self.results
            def work():
                try:
                    results.put((check_mystran_beam(request, 'runs', executable=executable, include_elements=include_elements), None))
                except Exception as exc:
                    results.put((None, exc))
            start_background(work, daemon=False)
            self.after(100, self.poll)
        self.attempt(action)

    def poll(self):
        try:
            checked, error = self.results.get_nowait()
        except queue.Empty:
            self.after(100, self.poll); return
        self.busy = False; self.sync_controls()
        if error:
            self.show(str(error)); messagebox.showerror('Beam benchmark', str(error), parent=self); return
        if checked.report.get('passed'):
            self.attempt(lambda: self.load_run(checked.directory))
        else:
            report = checked.report
            self.show(f"{report['status']} · MYSTRAN {report['native_version']}\n"
                      +'\n'.join(f'{key}: {value:.6g}' for key, value in report['checks'].items())
                      +f'\n\nDiagnostics: {checked.directory}\nBeam stress recovery is not certified.')

    def close(self):
        if self.busy:
            messagebox.showinfo('Beam benchmark', 'Wait for the bounded native job to finish.', parent=self)
        else:
            self.destroy()
