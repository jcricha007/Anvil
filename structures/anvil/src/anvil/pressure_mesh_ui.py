"""Prepare a new structural mesh from verified CFD wall evidence."""
from copy import deepcopy
from pathlib import Path
import queue
import threading

from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .background import start_background
from .cfd_transfer import _digest
from .pressure_mesh import mesh_pressure_boundary, read_pressure_mesh, PressureMeshRequest
from .solid_scene import surface_grid


def mesh_worker(arguments, messages, cancel):
    try:
        folder = mesh_pressure_boundary(**arguments, cancel_event=cancel)
        def checkpoint():
            if cancel.is_set(): raise InterruptedError('CFD wall meshing canceled.')
        messages.put((read_pressure_mesh(folder, checkpoint=checkpoint), None))
    except Exception as exc:
        messages.put((None, exc))


class PressureMeshDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Prepare solid from CFD wall'); self.resize(1050, 760)
        self.busy = False; self._closing = False; self.loaded = None; self.source = None
        self.messages = queue.Queue(); self.cancel = threading.Event()
        self.workspace_pin = self.workspace_digest()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Fill a verified closed CFD wall with a new structural volume. '
            'This creates a homogeneous solid fixture; skins, spars, materials and restraints are not inferred.')
        note.setWordWrap(True); layout.addWidget(note)
        self.setup = Q.QWidget(); form = Q.QFormLayout(self.setup); layout.addWidget(self.setup)
        self.fields = {}
        for key, label, value in [('source', 'WHISPER run / pressure bundle', ''), ('marker', 'Closed wall marker', 'aircraft'),
            ('reference', 'Opposing pressure [Pa]', '101325'), ('size', 'Interior target [mm]', '30'),
            ('fixture_min', 'Optional fixture box minimum x, y, z [m]', ''),
            ('fixture_max', 'Optional fixture box maximum x, y, z [m]', ''),
            ('output', 'Retained mesh folder', str(Path('runs').resolve())), ('timeout', 'Mesh timeout [s]', '600')]:
            field = Q.QLineEdit(value); self.fields[key] = field; form.addRow(label, field)
            field.textChanged.connect(self.invalidate)
        choose = Q.QPushButton('Choose CFD evidence'); choose.clicked.connect(self.choose); form.addRow(choose)
        current = Q.QPushButton('Use current WHISPER result'); current.clicked.connect(self.use_current); form.addRow(current)
        current.setVisible(getattr(parent, '_skyfall_design_bridge', None) is not None)
        self.initial_convergence = Q.QCheckBox('Allow initially converged uniform flow')
        self.initial_convergence.setToolTip('Requires absolute equation residual and all other convergence checks; only waives residual drop for a uniform-flow fixture.')
        self.initial_convergence.toggled.connect(self.invalidate); form.addRow(self.initial_convergence)
        policy = Q.QLabel('Saved pressure bundles retain their captured marker, opposing pressure and convergence policy.')
        policy.setWordWrap(True); form.addRow(policy)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        self.plotter.set_background('#101010'); layout.addWidget(self.plotter.interactor, 1)
        self.status = Q.QLabel('The active model remains unchanged until you apply a checked mesh.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        buttons = Q.QHBoxLayout(); layout.addLayout(buttons)
        self.run_button = Q.QPushButton('Generate structural mesh'); self.run_button.clicked.connect(self.begin)
        self.apply_button = Q.QPushButton('Use mesh in ANVIL'); self.apply_button.clicked.connect(self.apply); self.apply_button.setEnabled(False)
        self.cancel_button = Q.QPushButton('Cancel task'); self.cancel_button.clicked.connect(self.cancel_task); self.cancel_button.setEnabled(False)
        for button in (self.run_button, self.apply_button, self.cancel_button): buttons.addWidget(button)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)
        self.use_current()

    def workspace_digest(self):
        parent = self.parent()
        return _digest(dict(mesh=parent.mesh.model_dump(mode='json') if parent.mesh else None,
            case=parent.case.model_dump(mode='json') if parent.case else None, dirty=parent.geometry_dirty,
            inputs={key: parent.value(key) for key in parent.inputs}))

    def invalidate(self, *_):
        self.loaded = None
        if hasattr(self, 'apply_button'): self.apply_button.setEnabled(False); self.plotter.clear()

    def choose(self):
        path = Q.QFileDialog.getExistingDirectory(self, 'Select CFD evidence')
        if path:
            self.fields['source'].setText(path)
            self.source = None
            if (Path(path) / 'whisper-evidence.json').is_file():
                self.fields['marker'].setText('modelSurface')
                self.initial_convergence.setChecked(False)
            elif self.fields['marker'].text() == 'modelSurface':
                self.fields['marker'].setText('aircraft')

    def use_current(self):
        bridge = getattr(self.parent(), '_skyfall_design_bridge', None)
        if bridge is None: return
        try:
            source = bridge.pressure_mesh_source()
            if source:
                self.fields['source'].setText(source['evidence']); self.source = deepcopy(source)
        except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def begin(self):
        if self.busy: return
        try:
            if self.workspace_digest() != self.workspace_pin:
                raise ValueError('Active model changed; reopen structural mesh preparation.')
            def text(key): return self.fields[key].text().strip()
            def corner(key): return tuple(float(v.strip()) for v in text(key).split(',')) if text(key) else None
            request = PressureMeshRequest(mesh_size_m=float(text('size'))/1000,
                fixture_min_m=corner('fixture_min'), fixture_max_m=corner('fixture_max'))
            args = dict(source=text('source'), output=text('output'), request=request.model_dump(mode='json'),
                        marker=text('marker'), reference_pressure_pa=float(text('reference')), timeout_s=float(text('timeout')),
                        allow_initially_converged=self.initial_convergence.isChecked())
            if not args['source']: raise ValueError('Select verified CFD evidence.')
            self.captured_source = deepcopy(self.source) if self.source and Path(text('source')).resolve() == Path(self.source['evidence']).resolve() else None
            self.invalidate(); self.busy = True; self.cancel.clear(); self.setup.setEnabled(False)
            self.run_button.setEnabled(False); self.cancel_button.setEnabled(True)
            self.status.setText('Verifying CFD evidence and generating a structural volume with the identical wall facets…')
            messages, cancel = self.messages, self.cancel
            start_background(lambda: mesh_worker(args, messages, cancel))
        except Exception as exc: self.status.setText(str(exc))

    def cancel_task(self):
        self.cancel.set(); self.status.setText('Cancel requested; waiting for the native worker to stop…')

    def cancel_event_set(self):
        """Shared host cancellation hook used by pressure pipeline dialogs."""
        self.cancel_task()

    def poll(self):
        try: loaded, error = self.messages.get_nowait()
        except queue.Empty: return
        self.busy = False; self.setup.setEnabled(True); self.run_button.setEnabled(True); self.cancel_button.setEnabled(False)
        if self._closing: self.reject(); return
        if error or self.cancel.is_set() or self.workspace_digest() != self.workspace_pin:
            self.invalidate(); self.status.setText(str(error or 'Canceled or model changed. Retained mesh remains available for explicit review.')); return
        self.loaded = loaded; self.apply_button.setEnabled(True)
        self.plotter.clear(); self.plotter.add_mesh(surface_grid(loaded['mesh']), color='#b4c9d5', show_edges=False)
        self.plotter.view_isometric(); self.plotter.reset_camera(); self.plotter.render()
        c = loaded['report']['checks']
        self.status.setText(f"Checked {c['nodes']:,} nodes / {c['elements']:,} C3D10 elements. "
                           'Applying replaces the active mesh and assignments. Then choose material and explicitly fix a node set before pressure analysis.')

    def apply(self):
        if self.loaded is None: return
        if self.workspace_digest() != self.workspace_pin:
            self.invalidate(); self.status.setText('Active model changed. Reopen mesh preparation.'); return
        parent = self.parent()
        # A shared wall is linked only to the exact host source captured before
        # generation; an independently selected folder cannot infer a design ID.
        bridge = getattr(parent, '_skyfall_design_bridge', None)
        try: current = bridge.pressure_mesh_source() if bridge is not None else None
        except (ValueError, OSError): current = None
        parent.set_mesh(self.loaded['mesh'], self.loaded['directory'])
        parent._skyfall_linked_mesh = parent.mesh if self.captured_source and current == self.captured_source else None
        parent._skyfall_pressure_mesh_source = deepcopy(self.captured_source)
        parent.statusBar().showMessage('CFD wall volume ready. Select material and restraints, then open CFD pressure load case / results.')
        self.accept()

    def done(self, result):
        if self.busy: self._closing = True; self.cancel_task(); return
        self.timer.stop(); self.plotter.close(); super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy: self._closing = True; self.cancel_task(); event.ignore()
        else: self.done(Q.QDialog.Rejected); event.accept()
