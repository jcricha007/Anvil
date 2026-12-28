"""Modal source review and explicit allowable authoring in the Skyfall workspace."""
import json
from pathlib import Path
import queue
import threading

from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .beam_archives import _json
from .strength_archives import (read_strength_request, write_strength_request,
    save_strength_run, read_strength_run, export_strength_csv)
from .strength_documents import (validate_strength_document, empty_strength_document,
                                 document_from_request)
from .strength_models import StrengthRequest, SOURCE_KINDS, SCOPE, request_template, assess_strength
from .strength_sources import read_strength_source


def strength_worker(action, document, output, archive, messages, cancel):
    def checkpoint():
        if cancel.is_set(): raise InterruptedError('Strength task canceled.')
    try:
        checkpoint()
        if action == 'open':
            value = read_strength_run(output, checkpoint=checkpoint)
        elif action == 'csv':
            value = export_strength_csv(archive, output, checkpoint=checkpoint)
        elif action == 'template':
            source = read_strength_source(document['source_kind'], document['source_directory'], checkpoint=checkpoint)
            value = dict(template=request_template(source), materials=source.materials)
        else:
            request = StrengthRequest.model_validate(_json(document['request_text'].encode('utf-8'), 'allowable request'))
            if request.source_kind != document['source_kind']: raise ValueError('Select the source kind used by the request.')
            if action == 'save':
                destination = save_strength_run(request, document['source_directory'], output, checkpoint=checkpoint)
                value = read_strength_run(destination, checkpoint=checkpoint)
            elif action == 'review':
                source = read_strength_source(request.source_kind, document['source_directory'], checkpoint=checkpoint)
                value = dict(result=assess_strength(request, source, checkpoint=checkpoint))
            else: raise ValueError('Unknown strength task.')
        checkpoint()
        messages.put((action, value, None))
    except Exception as exc:
        messages.put((action, None, exc))


class StrengthAssessmentDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Strength assessment')
        self.resize(1120, 780)
        self.busy = self._closing = False
        self._loading = True
        self.archive = self.result = None
        self.messages = queue.Queue(); self.cancel_event = threading.Event()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel(SCOPE); note.setWordWrap(True); layout.addWidget(note)
        form = Q.QFormLayout(); layout.addLayout(form)
        self.source_kind = Q.QComboBox(); self.source_kind.addItems(SOURCE_KINDS)
        self.source_directory = Q.QLineEdit(); self.source_directory.setMaxLength(4096)
        form.addRow('Checked source kind', self.source_kind)
        form.addRow('Checked run folder', self.source_directory)
        choose = Q.QHBoxLayout(); layout.addLayout(choose)
        self.buttons = []

        def button(label, action, row):
            item = Q.QPushButton(label); item.clicked.connect(action); row.addWidget(item); self.buttons.append(item)
            return item

        button('Choose checked run', self.choose_source, choose)
        button('Replay source / prepare blank cards', lambda: self.start('template'), choose)
        button('Open authored cards', self.open_request, choose)
        button('Save authored cards', self.save_request, choose)
        tabs = Q.QTabWidget(); layout.addWidget(tabs, 1)
        self.editor = Q.QPlainTextEdit(); tabs.addTab(self.editor, 'Source-bound allowables [Pa]')
        self.results = Q.QPlainTextEdit(); self.results.setReadOnly(True); tabs.addTab(self.results, 'Assessment and provenance')
        self.tabs = tabs
        actions = Q.QHBoxLayout(); layout.addLayout(actions)
        button('Review assessment', lambda: self.start('review'), actions)
        button('Save portable assessment', self.save_analysis, actions)
        button('Open assessment', self.open_analysis, actions)
        self.export_button = button('Export governing CSV', self.export_csv, actions)
        self.cancel_button = Q.QPushButton('Cancel task'); self.cancel_button.clicked.connect(self.cancel_task)
        actions.addWidget(self.cancel_button); self.cancel_button.setEnabled(False)
        self.status = Q.QLabel(); self.status.setWordWrap(True); layout.addWidget(self.status)
        self.source_kind.currentTextChanged.connect(self.changed)
        self.source_directory.textChanged.connect(self.changed); self.editor.textChanged.connect(self.changed)
        draft = getattr(parent, '_anvil_tool_documents', {}).get('strength', empty_strength_document())
        self.set_document(draft)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)

    def document(self):
        return validate_strength_document(dict(schema_version='1.0', kind='strength_editor_draft',
            source_kind=self.source_kind.currentText(), source_directory=self.source_directory.text(),
            request_text=self.editor.toPlainText()))

    def set_document(self, document):
        document = validate_strength_document(document)
        self._loading = True
        self.source_kind.setCurrentText(document['source_kind'])
        self.source_directory.setText(document['source_directory']); self.editor.setPlainText(document['request_text'])
        self._loading = False; self.changed()

    def changed(self, *_):
        if self._loading: return
        self.result = self.archive = None; self.results.clear(); self.export_button.setEnabled(False)
        try:
            draft = self.document()
            parent = self.parent()
            if not hasattr(parent, '_anvil_tool_documents'): parent._anvil_tool_documents = {}
            parent._anvil_tool_documents['strength'] = draft
            self.status.setText('Raw draft retained. Replay a checked run, then author allowables and their evidence. '
                'Blank cards deliberately cannot produce an assessment.')
        except ValueError as exc: self.status.setText(str(exc))

    def choose_source(self):
        path = Q.QFileDialog.getExistingDirectory(self, 'Select independently checked linear static source')
        if path: self.source_directory.setText(path)

    def open_request(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Open source-bound allowable cards', '', 'JSON (*.json)')
        if path:
            try: self.set_document(document_from_request(read_strength_request(path), self.source_directory.text()))
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def save_request(self):
        try: request = StrengthRequest.model_validate(_json(self.document()['request_text'].encode('utf-8'), 'allowables'))
        except ValueError as exc: self.status.setText(str(exc)); return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Save authored allowable cards', 'strength-request.json', 'JSON (*.json)')
        if path:
            try:
                source = Path(self.source_directory.text()).resolve()
                if source in Path(path).resolve().parents: raise ValueError('Save outside the checked source archive.')
                write_strength_request(request, path); self.status.setText('Saved authored allowable cards: '+path)
            except (ValueError, OSError) as exc: self.status.setText(str(exc))

    def save_analysis(self):
        output = Q.QFileDialog.getExistingDirectory(self, 'Save portable assessment and source evidence')
        if output: self.start('save', output)

    def open_analysis(self):
        output = Q.QFileDialog.getExistingDirectory(self, 'Open and independently replay strength assessment')
        if output: self.start('open', output)

    def export_csv(self):
        if self.archive is None: return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Export governing criterion locations', 'strength-governing.csv', 'CSV (*.csv)')
        if path: self.start('csv', path)

    def start(self, action, output=None):
        if self.busy: return
        try: document = self.document()
        except ValueError as exc: self.status.setText(str(exc)); return
        archive = self.archive
        if action == 'csv' and archive is None: return
        if action != 'csv':
            self.result = self.archive = None; self.results.clear()
        self._task_document = document
        self.busy = True; self.cancel_event.clear(); self.set_busy_controls()
        self.status.setText('Independently replaying source evidence and assessment; cancellation is available.')
        messages, cancel = self.messages, self.cancel_event
        start_background(lambda: strength_worker(action, document, output, archive, messages, cancel))

    def set_busy_controls(self):
        for widget in (self.source_kind, self.source_directory, self.editor, *self.buttons):
            widget.setEnabled(not self.busy)
        self.export_button.setEnabled(not self.busy and self.archive is not None)
        self.cancel_button.setEnabled(self.busy)

    def cancel_task(self):
        self.cancel_event.set(); self.status.setText('Cancel requested; waiting for the current replay checkpoint.')

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except queue.Empty: return
        self.busy = False; self.set_busy_controls()
        if self._closing:
            self.timer.stop(); super().reject(); return
        if error is not None:
            self.result = self.archive = None; self.results.clear(); self.set_busy_controls()
            from pydantic import ValidationError
            if isinstance(error, ValidationError):
                issues = error.errors()
                first = issues[0]
                self.status.setText(f"{len(issues)} invalid request value(s). "+
                    '.'.join(str(part) for part in first['loc'])+': '+first['msg'])
            else: self.status.setText(str(error)[:1200])
            return
        try:
            if self.cancel_event.is_set(): raise InterruptedError('Strength task canceled; result not displayed.')
            if self.document() != self._task_document: raise ValueError('Draft changed during replay; review again.')
            if action == 'template':
                self.editor.setPlainText(json.dumps(value['template'], indent=2))
                self.results.setPlainText('Checked elastic material identity and assignments:\n'+json.dumps(value['materials'], indent=2))
                self.status.setText('Source replay passed. Enter explicit strength magnitudes, environment and provenance; no allowables were assumed.')
            elif action == 'csv': self.status.setText('Exported independently replayed assessment: '+str(value))
            else:
                if action in ('save', 'open'):
                    self.set_document(document_from_request(value['request'], value['directory']/'source'))
                    self.archive = value['directory']
                self.display(value['result']); self.set_busy_controls()
        except (ValueError, InterruptedError) as exc: self.status.setText(str(exc))

    def display(self, result):
        self.result = result
        lines = [result['scope'], result['qualification'], result['convention'], '',
            'Assessment: '+result['status'], 'Case: '+result['source_case_sha256'],
            'Evidence: '+result['source_evidence_sha256'],
            f"Load factor: {result['load_factor']:g}; evaluated samples: {result['sample_count']}",
            'Environment (user declared): '+json.dumps(result['environment']), '']
        for row in result['criteria']:
            factor = 'unbounded (zero demand)' if row['reserve_factor'] is None else f"{row['reserve_factor']:.8g}"
            margin = 'not finite (zero demand)' if row['margin'] is None else f"{row['margin']:.8g}"
            lines.extend([row['material_id']+' / '+row['criterion'],
                f"  Demand {row['factored_demand_pa']:.8g} Pa; allowable {row['allowable_pa']:.8g} Pa; RF {factor}; margin {margin}",
                '  Governing location: '+json.dumps(row['location'], sort_keys=True),
                '  Evidence: '+row['allowable_source']+' | revision '+row['allowable_revision'],
                '  Qualification declaration: '+row['qualification']+' | '+row['qualification_basis']])
        lines.extend(['', 'Governing criterion: '+result['governing']['material_id']+' / '+result['governing']['criterion']])
        self.results.setPlainText('\n'.join(lines)); self.tabs.setCurrentWidget(self.results)
        self.status.setText('Assessment recomputed from checked source evidence and authored cards. '+
            ('Portable archive: '+str(self.archive) if self.archive else 'Save portable assessment to retain and export this review.'))

    def reject(self):
        if self.busy:
            self._closing = True; self.cancel_task(); return
        self.timer.stop(); super().reject()

    def closeEvent(self, event):
        if self.busy:
            self._closing = True; self.cancel_task(); event.ignore()
        else:
            self.timer.stop(); super().closeEvent(event)
