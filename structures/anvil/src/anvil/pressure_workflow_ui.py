"""Guided source, material/support, pressure preview and native solve dialog."""
import queue
import threading
from copy import deepcopy
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .background import start_background
from .cfd_transfer import _digest
from .curved_transfer import SurfaceTransferOptions
from .pressure_workflow import (ALL_EXTERIOR, prepare_case, pressure_grid, workflow_worker)
from .solid_scene import surface_grid


class PressureStudyDialog(Q.QDialog):
    @property
    def pressure_source(self):
        return self._pressure_source

    @pressure_source.setter
    def pressure_source(self, value):
        from .fitted_bridge import remember
        self._pressure_source = value
        self.installed_pressure_link = remember(self.parent(), value)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('WHISPER to ANVIL | Pressure load case')
        self.resize(1260, 820)
        self.busy = False; self._closing = False; self.preview = None; self.review = None
        self.result_from_current_study = False
        self.pressure_source = None
        self.preview_source = None
        self.messages = queue.Queue(); self.cancel_event = threading.Event()
        self.workspace_pin = self.workspace_digest()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('1 Select CFD evidence   2 Set material and restraints   3 Preview pressures   4 Solve and review')
        note.setWordWrap(True); layout.addWidget(note)
        split = Q.QSplitter(); layout.addWidget(split, 1)
        setup = Q.QWidget(); form = Q.QFormLayout(setup)
        form.setRowWrapPolicy(Q.QFormLayout.WrapAllRows)
        form.setFieldGrowthPolicy(Q.QFormLayout.AllNonFixedFieldsGrow)
        scroll = Q.QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(setup)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(380); split.addWidget(scroll)
        self.fields = {}
        def entry(key, label, value):
            widget = Q.QLineEdit(str(value)); self.fields[key] = widget; form.addRow(label, widget)
            widget.textChanged.connect(self.invalidate)
            return widget
        entry('source', 'WHISPER run / Windows capsule / pressure bundle', '')
        choose = Q.QPushButton('Choose CFD folder'); choose.clicked.connect(self.choose_source); form.addRow(choose)
        self.source_note = Q.QLabel('Independently selected CFD evidence.')
        self.source_note.setWordWrap(True)
        if getattr(parent, '_skyfall_design_bridge', None):
            linked_source = Q.QPushButton('Use current WHISPER result')
            linked_source.clicked.connect(self.use_current_source); form.addRow(linked_source)
            form.addRow(self.source_note)
        entry('marker', 'CFD wall marker', 'aircraft')
        entry('reference', 'Opposing pressure [Pa]', 101325)
        info = Q.QLabel('Runs and Windows capsules are captured and checked for convergence before preview. A saved pressure bundle retains its own marker and reference pressure.')
        info.setWordWrap(True); form.addRow(info)
        self.initial_convergence = Q.QCheckBox('Allow initially converged uniform flow')
        self.initial_convergence.setToolTip('Only waives residual drop when every recorded equation residual already meets the absolute threshold. All other convergence and transfer checks remain required.')
        self.initial_convergence.toggled.connect(self.invalidate); form.addRow(self.initial_convergence)
        material = parent.case.material if parent.case else getattr(parent, "_skyfall_static_material", None)
        entry('name', 'New study name', 'CFD pressure study')
        entry('E', 'Young modulus [Pa]', material.young_modulus_pa if material else 70e9)
        entry('nu', 'Poisson ratio', material.poisson_ratio if material else .3)
        self.support = Q.QComboBox(); self.region = Q.QComboBox()
        if parent.case and parent.case.supports: self.support.addItem('Keep active restraints', None)
        for name in sorted(parent.mesh.face_regions if parent.mesh else {}): self.support.addItem(name, name)
        self.region.addItem(ALL_EXTERIOR)
        self.region.addItems(sorted(parent.mesh.face_regions if parent.mesh else {}))
        form.addRow('Clamp XYZ on region', self.support); form.addRow('Pressure target region', self.region)
        support_note = Q.QLabel('Clamps must represent the intended test fixture. This does not create flight inertial relief or internal airframe structure.')
        support_note.setWordWrap(True); form.addRow(support_note)
        self.support.currentIndexChanged.connect(self.invalidate); self.region.currentIndexChanged.connect(self.invalidate)
        self.mapping = Q.QComboBox()
        self.mapping.addItem('Bounded projection between meshes', 'projected')
        self.mapping.addItem('Shared boundary: quadratic face loads', 'shared-quadratic')
        self.mapping.addItem('Coincident planar patch: quadratic transfer', 'planar-quadratic')
        if parent.mesh and parent.mesh.provenance.get('shared_surface_sha256'):
            self.mapping.setCurrentIndex(1)
        form.addRow('Pressure transfer', self.mapping)
        entry('distance', 'Maximum projection distance [mm]', 1)
        entry('angle', 'Maximum normal angle [deg]', 30)
        entry('area', 'Maximum area difference [%]', 3)
        entry('fraction', 'Maximum offset / facet edge', .2)
        for key in ('distance', 'angle', 'area', 'fraction'):
            self.fields[key].setEnabled(self.mapping.currentData() == 'projected')
        self.mapping.currentIndexChanged.connect(self.mapping_changed)
        entry('output', 'Retained runs folder', str(Path('runs').resolve()))
        entry('solver', 'CalculiX executable (optional)', parent.value('executable') if 'executable' in parent.inputs else '')
        entry('timeout', 'Native solve timeout [s]', 600)
        self.preview_button = Q.QPushButton('Preview verified CFD loads'); self.preview_button.clicked.connect(self.begin_preview)
        self.solve_button = Q.QPushButton('Run CalculiX'); self.solve_button.clicked.connect(self.begin_solve); self.solve_button.setEnabled(False)
        self.open_button = Q.QPushButton('Open saved CFD-to-FEA result'); self.open_button.clicked.connect(self.open_run)
        self.load_button = Q.QPushButton('View result in ANVIL'); self.load_button.clicked.connect(self.load_result); self.load_button.setEnabled(False)
        self.viewport_button = Q.QPushButton("View pressure on aircraft")
        self.viewport_button.setEnabled(False)
        self.viewport_button.clicked.connect(self.view_pressure)
        self.action_buttons = (self.preview_button, self.viewport_button, self.solve_button,
                               self.open_button, self.load_button)
        self.setup = setup
        right = Q.QWidget(); right_layout = Q.QVBoxLayout(right); split.addWidget(right)
        self.plotter = None
        self._view = right
        self._creating_view = False
        self.details = Q.QPlainTextEdit(); self.details.setReadOnly(True); right_layout.addWidget(self.details, 1)
        split.setStretchFactor(0, 0); split.setStretchFactor(1, 1)
        self.status = Q.QLabel('Pressure-only steady CFD. Set assumptions and preview before running the structural solver.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        actions = Q.QHBoxLayout(); layout.addLayout(actions)
        for button in self.action_buttons: actions.addWidget(button)
        self.cancel_button = Q.QPushButton('Cancel active task'); self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_event_set); actions.addWidget(self.cancel_button)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)
        if getattr(parent, '_skyfall_design_bridge', None):
            self.use_current_source()

    def showEvent(self, event):
        super().showEvent(event)
        if self.plotter is None and not self._closing and not self._creating_view:
            # A pressure job may finish or be cancelled before the window opens.
            # Create the native interactor only once its Qt parent has a window.
            self._creating_view = True
            try:
                self.plotter = QtInteractor(self._view, auto_update=False, multi_samples=0)
            finally:
                self._creating_view = False
            self.plotter.set_background('#101010')
            self._view.layout().insertWidget(0, self.plotter.interactor, 2)
            self._redraw()

    def _redraw(self):
        plot = self.plotter
        if plot is None or self._closing:
            return
        plot.clear()
        if self.review is not None:
            grid = surface_grid(self.review['case'].mesh, self.review['result'], 1)
            plot.add_mesh(grid, scalars='nodal_von_mises_pa', cmap='turbo', scalar_bar_args={'color': 'white'})
        elif self.preview is not None:
            plot.add_mesh(surface_grid(self.preview['case'].mesh), color='#b6c3ce', opacity=.25)
            plot.add_mesh(pressure_grid(self.preview['packet']), scalars='Gauge pressure Pa',
                          cmap='coolwarm', scalar_bar_args={'color': 'white'})
        elif self.parent().mesh:
            plot.add_mesh(surface_grid(self.parent().mesh), color='#aab7c4', opacity=.6)
        plot.view_isometric()
        plot.reset_camera()
        plot.render()

    def use_current_source(self):
        bridge = getattr(self.parent(), '_skyfall_design_bridge', None)
        if bridge is None:
            return
        try:
            source = bridge.pressure_source()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.source_note.setText(str(exc))
            return
        self.invalidate()
        self.fields['source'].setText(source['evidence'])
        self.pressure_source = deepcopy(source)
        self.source_note.setText('WHISPER run ' + source['id'][:12]
            + ' | design ' + source['revision'][:12] + '. Preview verifies convergence and load transfer.')

    def captured_source(self):
        """Keep the chosen run identity even if a newer WHISPER run finishes."""
        source = self.pressure_source
        if source and Path(source['evidence']).resolve() == Path(self.text('source')).resolve():
            return deepcopy(source)
        self.pressure_source = None
        self.source_note.setText('Independently selected CFD evidence. Choose Use current WHISPER result to link reruns.')
        return None

    def workspace_digest(self):
        parent = self.parent()
        return _digest(dict(mesh=parent.mesh.model_dump(mode='json') if parent.mesh else None,
                            case=parent.case.model_dump(mode='json') if parent.case else None,
                            geometry_dirty=parent.geometry_dirty,
                            E=parent.value('E'), nu=parent.value('nu')))

    def invalidate(self, *_):
        self.preview = None; self.review = None
        self.preview_source = None
        self.result_from_current_study = False
        if hasattr(self, 'solve_button'):
            self.viewport_button.setEnabled(False)
            self.solve_button.setEnabled(False); self.load_button.setEnabled(False)
            self.details.clear()
            self.status.setText('Settings changed. Preview the pressure transfer again.')
            if self.plotter is not None:
                self.plotter.clear()

    def text(self, key): return self.fields[key].text().strip()

    def mapping_changed(self):
        for key in ('distance', 'angle', 'area', 'fraction'):
            self.fields[key].setEnabled(self.mapping.currentData() == 'projected')
        self.invalidate()

    def arguments(self):
        parent = self.parent()
        if self.workspace_digest() != self.workspace_pin or parent.geometry_dirty:
            raise ValueError('Active model changed. Reopen the CFD pressure workflow for the current mesh.')
        if parent.mesh is None: raise ValueError('Open or generate a structural volume mesh first.')
        material = dict(young_modulus_pa=float(self.text('E')), poisson_ratio=float(self.text('nu')))
        active = parent.case.material if parent.case else getattr(parent, "_skyfall_static_material", None)
        if active and all(getattr(active, key) == value for key, value in material.items()):
            material['name'] = active.name
        case = prepare_case(parent.mesh, name=self.text('name'),
                            material=material,
                            support_region=self.support.currentData(),
                            existing_supports=parent.case.supports if parent.case else ())
        if self.mapping.currentData() == 'shared-quadratic':
            from .shared_surface_transfer import OPTIONS
            options = dict(OPTIONS)
        elif self.mapping.currentData() == 'planar-quadratic':
            options = None
        else:
            options = SurfaceTransferOptions(max_distance_m=float(self.text('distance'))/1000,
                max_normal_angle_deg=float(self.text('angle')), max_relative_area_error=float(self.text('area'))/100,
                max_local_offset_fraction=float(self.text('fraction'))).model_dump(mode='json')
        return case, self.region.currentText(), options

    def choose_source(self):
        value = Q.QFileDialog.getExistingDirectory(self, 'Choose WHISPER run or captured pressure bundle')
        if value:
            self.fields['source'].setText(value)
            if (Path(value) / 'whisper-evidence.json').is_file():
                self.fields['marker'].setText('modelSurface')
                self.initial_convergence.setChecked(False)
            elif self.fields['marker'].text() == 'modelSurface':
                self.fields['marker'].setText('aircraft')

    def start(self, action, arguments):
        if self.busy: return
        self.busy = True; self.setup.setEnabled(False); self.cancel_event = threading.Event()
        for button in self.action_buttons: button.setEnabled(False)
        self.cancel_button.setEnabled(True); self.status.setText('Running '+action+'; retained evidence will be checked before display.')
        arguments['cancel_event'] = self.cancel_event
        messages = self.messages
        start_background(lambda: workflow_worker(messages, action, arguments))
        if action == 'solve':
            parent = self.parent()
            parent._skyfall_pressure_case = arguments['current_case']
            parent._skyfall_pressure_source = deepcopy(self.preview_source)
            parent._skyfall_pressure_recipe = dict(fields={key: self.text(key) for key in self.fields},
                support=self.support.currentData(), region=self.region.currentText(), mapping=self.mapping.currentData(),
                allow_initially_converged=self.initial_convergence.isChecked())
            callback = getattr(parent, '_skyfall_analysis_event', None)
            if callback:
                callback('started', kind='pressure', upstream=deepcopy(self.preview_source),
                         source=self.text('source'), inputs={key: self.preview['audit'][key]
                             for key in ('pressure_sha256', 'source_case_sha256')})

    def begin_preview(self):
        try:
            case, region, options = self.arguments()
            if not self.text('source'): raise ValueError('Choose CFD evidence first.')
            self.invalidate()
            self.preview_source = self.captured_source()
            self.start('preview', dict(source=self.text('source'), case=case, region=region,
                       output=self.text('output'), marker=self.text('marker'),
                       reference_pressure_pa=float(self.text('reference')), mapping_options=options,
                       allow_initially_converged=self.initial_convergence.isChecked()))
        except Exception as exc: self.status.setText(str(exc))

    def begin_solve(self):
        try:
            if not self.preview: raise ValueError('Preview the current study first.')
            case, region, options = self.arguments()
            timeout = float(self.text('timeout'))
            if not np.isfinite(timeout) or not 0 < timeout <= 3600: raise ValueError('Solve timeout must be in (0, 3600] seconds.')
            self.start('solve', dict(preview=self.preview, current_case=case, region=region,
                       mapping_options=options, output=self.text('output'), executable=self.text('solver') or None,
                       timeout_s=timeout))
        except Exception as exc: self.status.setText(str(exc))

    def open_run(self):
        directory = Q.QFileDialog.getExistingDirectory(self, 'Open combined one-way coupling result')
        if directory:
            self.invalidate(); self.start('open', dict(directory=directory))

    def cancel_event_set(self):
        self.cancel_event.set(); self.cancel_button.setEnabled(False)
        self.status.setText('Cancel requested; preserving native diagnostics.')

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except queue.Empty: return
        self.busy = False; self.setup.setEnabled(True); self.cancel_button.setEnabled(False)
        stale = action != 'open' and self.workspace_digest() != self.workspace_pin
        if action == 'solve':
            callback = getattr(self.parent(), '_skyfall_analysis_event', None)
            if callback:
                callback('finished', success=not error and not self.cancel_event.is_set() and not stale and not self._closing,
                    evidence=str((value or {}).get('coupling_directory', '')),
                    detail=str(error or ('Cancelled' if self.cancel_event.is_set() or self._closing else
                        'Model changed during the pressure solve; evidence retained.' if stale else
                        'Pressure transfer and structural solve completed.')))
        self.preview_button.setEnabled(True); self.open_button.setEnabled(True)
        if self._closing: self.reject(); return
        if self.cancel_event.is_set():
            self.invalidate(); self.status.setText('Canceled. Any completed archive remains on disk; reopen it explicitly.'); return
        if error:
            self.invalidate(); self.status.setText(str(error)); return
        if stale:
            self.invalidate(); self.status.setText('Model changed during the task. Reopen the workflow; completed evidence remains on disk.'); return
        if action == 'preview':
            self.review = None
            self.preview = value; audit = value['audit']; packet = value['packet']
            self.solve_button.setEnabled(True)
            self.viewport_button.setEnabled(hasattr(self.parent(), "loads_ui"))
            self._redraw()
            self.status.setText('Verified pressure snapshot and transfer preview. The active structural case has not changed.')
            rows = [f"Marker: {packet['marker']}; opposing pressure: {packet['reference_pressure_pa']:g} Pa",
                    f"CFD snapshot: {value['bundle']}", f"Applied force [N]: {np.array2string(np.array(audit['target_force_n']), precision=6, suppress_small=True)}",
                    f"Applied moment about origin [N m]: {np.array2string(np.array(audit['target_moment_nm']), precision=6, suppress_small=True)}"]
            if 'relative_area_error' in audit:
                rows.extend([f"Area difference: {audit['relative_area_error']:.3%}",
                    f"Maximum projection distances [mm]: {1000*audit['max_forward_distance_m']:.6g} / {1000*audit['max_reverse_distance_m']:.6g}",
                    f"Maximum matched normal angle: {audit['max_matched_normal_angle_deg']:.5g} deg",
                    audit['coverage']])
            rows.extend([audit['scope'], 'Preview colors are CFD pressure, not structural stress.'])
            self.details.setPlainText('\n'.join(rows))
        else:
            self.review = value; self.load_button.setEnabled(True); self.solve_button.setEnabled(False)
            self.result_from_current_study = action == 'solve'
            r = value['result']; displacement = np.linalg.norm(r['displacement_m'], axis=1)
            self._redraw()
            self.details.setPlainText(f"Verified archive: {value['coupling_directory']}\nActual maximum displacement: {displacement.max():.7g} m\n"
                                      f"Peak nodal von Mises: {max(r['nodal_von_mises_pa']):.7g} Pa\n"
                                      'Displayed at actual deformation (1x). Nodal stress is averaged. No material strength or flight qualification is implied.')
            self.status.setText('CFD and CalculiX evidence replay passed. View the result in ANVIL to change fields and deformation scale.')

    def view_pressure(self):
        if self.busy or not self.preview:
            return
        if self.workspace_digest() != self.workspace_pin:
            self.invalidate()
            self.status.setText("Model changed. Preview the new mesh first.")
            return
        self.parent().loads_ui.show_preview(self.preview, self.preview_source)
        self.accept()

    def load_result(self):
        if self.review:
            if self.result_from_current_study and self.workspace_digest() != self.workspace_pin:
                self.invalidate()
                self.status.setText('Model changed after the solve. Reopen the saved result explicitly; evidence remains on disk.')
                return
            parent = self.parent()
            linked = (self.result_from_current_study and self.workspace_digest() == self.workspace_pin
                      and getattr(parent, '_skyfall_linked_mesh', None) is parent.mesh)
            parent.load_review(self.review)
            parent._skyfall_linked_mesh = parent.mesh if linked else None
            self.accept()

    def done(self, result):
        if self.busy:
            self._closing = True; self.cancel_event_set(); return
        self.timer.stop()
        if self.plotter is not None:
            self.plotter.close()
            self.plotter = None
        super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy: self._closing = True; self.cancel_event_set(); event.ignore()
        else: self.done(Q.QDialog.Rejected); event.accept()


class PressureWorkbenchMixin:
    def open_pressure_mesh(self):
        from .pressure_mesh_ui import PressureMeshDialog
        self._skyfall_pressure_dialog = PressureMeshDialog(self)
        self._skyfall_pressure_dialog.exec()

    def open_pressure_comparison(self):
        from .pressure_envelope_ui import PressureEnvelopeDialog
        self._skyfall_pressure_dialog = PressureEnvelopeDialog(self)
        self._skyfall_pressure_dialog.exec()

    def open_pressure_study(self):
        self._skyfall_pressure_dialog = PressureStudyDialog(self)
        self._skyfall_pressure_dialog.exec()
