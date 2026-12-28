"""Source-bound authoring of dead-load and forced pressure-pattern histories."""
from pathlib import Path
from queue import Queue, Empty
from threading import Event

from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .cfd_transfer import _digest
from .pressure_history import (DRAFT_FIELD_LIMITS, SCOPE, settings_from,
    validate_pressure_history_draft, preview_pressure_history, prepare_pressure_history,
    read_pressure_history, run_pressure_history)


def pressure_history_worker(action, arguments, messages, cancel):
    def checkpoint():
        if cancel.is_set(): raise InterruptedError('Pressure-history task canceled.')
    try:
        if action == 'preview':
            value = preview_pressure_history(arguments['source'], arguments['settings'], checkpoint=checkpoint)
        elif action in {'open', 'review'}:
            value = read_pressure_history(arguments['directory'], checkpoint=checkpoint)
        else:
            options = dict(expected_source_sha256=arguments['pin'])
            if action == 'run':
                options.update(executable=arguments['executable'], cancel_event=cancel)
                execute = run_pressure_history
            else:
                options['checkpoint'] = checkpoint
                execute = prepare_pressure_history
            directory = execute(arguments['source'], arguments['settings'], arguments['output'], **options)
            value = read_pressure_history(directory, checkpoint=checkpoint)
        checkpoint()
        messages.put((action, value, None))
    except Exception as exc:
        messages.put((action, None, str(exc)))


class PressureHistoryDialog(Q.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | CFD pressure load histories')
        self.resize(1000, 820)
        self.busy = self._closing = False
        self.preview = self.loaded = self.input_pin = None
        self.messages, self.cancel = Queue(), Event()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel(SCOPE); note.setWordWrap(True); layout.addWidget(note)
        self.setup = Q.QWidget(); form = Q.QFormLayout(self.setup); layout.addWidget(self.setup)
        self.analysis = Q.QComboBox()
        self.analysis.addItem('Nonlinear elastic: proportional dead-load ramp', 'nonlinear')
        self.analysis.addItem('Forced modal response: prescribed factor history', 'forced')
        form.addRow('Analysis', self.analysis)
        self.fields = {}
        defaults = [('source', 'Verified CFD-to-FEA archive', ''), ('scale', 'Reference force multiplier', '1'),
            ('increment', 'Nonlinear load increment', '.1'), ('density', 'Density [kg/m³]', '2700'),
            ('modes', 'Retained modes', '6'), ('damping', 'Modal damping ratio', '.02'),
            ('dt', 'Time between factor samples [s]', '.0002'),
            ('factors', 'Load factors (comma or space separated)', '0, .5, 1, .5, 0'),
            ('timeout', 'Native solve timeout [s]', '300'),
            ('output', 'Retained histories folder', str(Path('runs').resolve())),
            ('executable', 'CalculiX executable (optional)', '')]
        for key, label, default in defaults:
            widget = Q.QLineEdit(default); widget.setMaxLength(DRAFT_FIELD_LIMITS[key])
            self.fields[key] = widget; form.addRow(label, widget)
        choose = Q.QPushButton('Choose pressure source'); choose.clicked.connect(self.choose_source); form.addRow(choose)
        self.assumptions = Q.QLabel(); self.assumptions.setWordWrap(True); form.addRow(self.assumptions)
        self.details = Q.QPlainTextEdit(); self.details.setReadOnly(True); layout.addWidget(self.details, 1)
        buttons = Q.QHBoxLayout(); layout.addLayout(buttons)
        self.buttons = {}
        for key, label, callback in [('preview', 'Verify source and preview', self.begin_preview),
            ('prepare', 'Save captured request', lambda: self.begin('prepare')),
            ('run', 'Run history', lambda: self.begin('run')), ('open', 'Open retained history', self.open_history),
            ('view', 'Review native result', self.view_result)]:
            button = Q.QPushButton(label); button.clicked.connect(callback); buttons.addWidget(button); self.buttons[key] = button
        self.cancel_button = Q.QPushButton('Cancel task'); self.cancel_button.clicked.connect(self.cancel_task)
        self.cancel_button.setEnabled(False); buttons.addWidget(self.cancel_button)
        self.status = Q.QLabel('Choose a retained pressure source and verify it before saving or solving.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        docs = getattr(parent, '_anvil_tool_documents', {}) if parent else {}
        if 'pressure_history' in docs:
            draft = validate_pressure_history_draft(docs['pressure_history'])
            self.analysis.setCurrentIndex(self.analysis.findData(draft['analysis']))
            for key, value in draft['fields'].items(): self.fields[key].setText(value)
            self.status.setText('Restored local source reference. Verify it on this device; choose its retained archive if unavailable.')
        for widget in self.fields.values(): widget.textChanged.connect(self.invalidate)
        self.analysis.currentIndexChanged.connect(self.mode_changed)
        self.mode_changed()
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)

    def draft(self):
        return validate_pressure_history_draft(dict(kind='pressure_history_draft', version=1,
            analysis=self.analysis.currentData(), fields={key: value.text() for key, value in self.fields.items()}))

    def persist_draft(self):
        parent = self.parent()
        if parent is not None:
            if not hasattr(parent, '_anvil_tool_documents'): parent._anvil_tool_documents = {}
            parent._anvil_tool_documents['pressure_history'] = self.draft()

    def invalidate(self, *_):
        self.preview = self.loaded = self.input_pin = None
        for key in ('prepare', 'run', 'view'): self.buttons[key].setEnabled(False)
        self.details.clear(); self.persist_draft()

    def mode_changed(self, *_):
        dynamic = self.analysis.currentData() == 'forced'
        for key in ('density', 'modes', 'damping', 'dt', 'factors'): self.fields[key].setEnabled(dynamic)
        self.fields['increment'].setEnabled(not dynamic)
        self.assumptions.setText('Physical-time samples; initially resting modal response. Check mode-count and timestep sensitivity.' if dynamic else
            'One monotonic proportional elastic ramp. Load factor is pseudo-time; no pressure follower loads or plasticity.')
        self.invalidate()

    def settings(self):
        get = lambda key: self.fields[key].text().strip()
        data = dict(analysis=self.analysis.currentData(), force_scale=float(get('scale')), timeout_s=float(get('timeout')))
        if data['analysis'] == 'nonlinear':
            data.update(initial_increment=float(get('increment')), maximum_increment=float(get('increment')))
        else:
            data.update(density_kg_m3=float(get('density')), modes=int(get('modes')), damping_ratio=float(get('damping')),
                dt_s=float(get('dt')), load_factors=[float(x) for x in get('factors').replace(',', ' ').split()])
        return settings_from(data).model_dump(mode='json')

    def choose_source(self):
        directory = Q.QFileDialog.getExistingDirectory(self, 'Choose a verified one-way pressure archive')
        if directory: self.fields['source'].setText(directory)

    def begin_preview(self):
        if self.busy: return
        try:
            arguments = dict(source=self.fields['source'].text().strip(), settings=self.settings())
            if not arguments['source'] or not Path(arguments['source']).is_dir():
                raise ValueError('Source unavailable. Choose its retained CFD-to-FEA archive.')
        except Exception as exc:
            self.status.setText(str(exc)); return
        self.invalidate(); self.start('preview', arguments)

    def begin(self, action):
        if self.busy or self.preview is None: return
        if _digest(self.draft()) != self.input_pin:
            self.invalidate(); self.status.setText('Inputs changed. Verify the pressure history again.'); return
        arguments = dict(source=self.fields['source'].text().strip(), settings=self.settings(),
            pin=self.preview['source_evidence_sha256'], output=self.fields['output'].text().strip(),
            executable=self.fields['executable'].text().strip() or None)
        self.start(action, arguments)

    def open_history(self):
        directory = Q.QFileDialog.getExistingDirectory(self, 'Open a retained pressure-history folder')
        if directory:
            self.invalidate(); self.start('open', dict(directory=directory))

    def restore_recipe(self, loaded):
        settings = loaded['recipe']['settings']
        values = dict(source=str(loaded['directory']/'source'), scale=str(settings['force_scale']),
                      timeout=str(settings['timeout_s']))
        if settings['analysis'] == 'nonlinear':
            values['increment'] = str(settings['initial_increment'])
        else:
            values.update(density=str(settings['density_kg_m3']), modes=str(settings['modes']),
                damping=str(settings['damping_ratio']), dt=str(settings['dt_s']),
                factors=', '.join(str(v) for v in settings['load_factors']))
        self.analysis.blockSignals(True)
        self.analysis.setCurrentIndex(self.analysis.findData(settings['analysis']))
        self.analysis.blockSignals(False)
        for key, text in values.items():
            self.fields[key].blockSignals(True); self.fields[key].setText(text); self.fields[key].blockSignals(False)
        self.mode_changed()

    def start(self, action, arguments):
        self.busy = True; self.cancel.clear(); self.setup.setEnabled(False)
        for button in self.buttons.values(): button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText('Verifying captured evidence and processing the pressure history…')
        self.input_pin = _digest(self.draft())
        messages, cancel = self.messages, self.cancel
        start_background(lambda: pressure_history_worker(action, arguments, messages, cancel))

    def cancel_task(self):
        self.cancel.set(); self.status.setText('Cancellation requested; waiting for the active task to stop.')

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except Empty: return
        self.busy = False; self.setup.setEnabled(True); self.cancel_button.setEnabled(False)
        self.buttons['preview'].setEnabled(True); self.buttons['open'].setEnabled(True)
        if self._closing: self.reject(); return
        if error or self.cancel.is_set() or self.input_pin != _digest(self.draft()):
            self.invalidate(); self.status.setText(error or 'Task canceled or inputs changed. Completed evidence remains on disk.'); return
        if action == 'preview':
            self.preview = value
            for key in ('prepare', 'run'): self.buttons[key].setEnabled(True)
            self.details.setPlainText(f"CFD run: {value['source_run_id']}\nPressure hash: {value['pressure_sha256']}\n"
                f"Source evidence: {value['source_evidence_sha256']}\nDerived request: {value['request_sha256']}\n"
                f"Scaled force [N]: {value['scaled_force_n']}\nScaled moment [N m]: {value['scaled_moment_nm']}\n"
                f"Restraints: {value['support_count']}\n\n{SCOPE}")
            self.status.setText('Verified. Saving captures the full source archive; running repeats source verification before native execution.')
        else:
            if action == 'open': self.restore_recipe(value)
            self.loaded = value
            self.buttons['view'].setEnabled(value['native'] is not None)
            self.details.setPlainText(f"Retained history: {value['directory']}\nStatus: {value['state']['status']}\n"
                f"CFD run: {value['recipe']['source_run_id']}\nPressure hash: {value['recipe']['pressure_sha256']}\n"
                f"Derived request: {value['recipe']['request_sha256']}\n\n{SCOPE}")
            self.status.setText('Native history independently replayed.' if value['native'] else 'Captured request saved. No native history has run.')
            if action == 'review': self.show_native_review()

    def view_result(self):
        if self.loaded is None or self.loaded['native'] is None: return
        self.start('review', dict(directory=str(self.loaded['directory'])))

    def show_native_review(self):
        try:
            path = self.loaded['directory']/'analysis'
            if self.loaded['recipe']['settings']['analysis'] == 'forced':
                from .forced_dynamics_ui import ForcedDynamicsDialog
                dialog = ForcedDynamicsDialog(self, archive=path)
            else:
                from .nonlinear_review import NonlinearReview
                from .nonlinear_review_ui import NonlinearReviewDialog
                dialog = NonlinearReviewDialog(NonlinearReview(path), self)
            dialog.exec()
        except Exception as exc: self.status.setText(str(exc))

    def done(self, result):
        if self.busy:
            self._closing = True; self.cancel_task(); return
        self.persist_draft(); self.timer.stop(); super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy:
            self._closing = True; self.cancel_task(); event.ignore()
        else:
            self.done(Q.QDialog.Rejected); event.accept()
