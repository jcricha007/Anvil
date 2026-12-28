"""Author, retain and reopen pressure case campaigns in the common workbench."""
import queue

from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .pressure_envelope_ui import PressureEnvelopeDialog, envelope_worker
from .pressure_campaigns import (read_pressure_campaign, review_campaign_sources,
                                save_pressure_campaign, validate_campaign_draft)


def campaign_worker(action, sources, pins, output, name, messages, cancel):
    def checkpoint():
        if cancel.is_set(): raise InterruptedError('Pressure campaign task canceled.')
    try:
        if action == 'compare':
            result = review_campaign_sources(sources, checkpoint=checkpoint)
        elif action == 'open-campaign':
            result = read_pressure_campaign(output, checkpoint=checkpoint)
        elif action == 'save-campaign':
            result = save_pressure_campaign(name, sources, output, checkpoint=checkpoint, return_review=True)
        else:
            envelope_worker(action, sources, pins, output, messages, cancel)
            return
        messages.put((action, result, None))
    except Exception as exc:
        messages.put((action, None, exc))


class PressureCampaignDialog(PressureEnvelopeDialog):
    def __init__(self, parent):
        self._pins = {}
        self._restoring = True
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Pressure load campaigns')
        class Labels(Q.QStyledItemDelegate):
            def createEditor(self, parent, option, index):
                editor = super().createEditor(parent, option, index)
                if hasattr(editor, 'setMaxLength'): editor.setMaxLength(80)
                return editor
        self.table.setItemDelegateForColumn(0, Labels(self.table))
        self.campaign_name = Q.QLineEdit('Pressure campaign')
        self.campaign_name.setMaxLength(120)
        form = Q.QFormLayout(); form.addRow('Campaign name', self.campaign_name)
        self.layout().insertLayout(1, form)
        actions = Q.QHBoxLayout()
        self.open_campaign_button = Q.QPushButton('Open campaign')
        self.open_campaign_button.clicked.connect(self.open_campaign)
        self.save_campaign_button = Q.QPushButton('Save portable campaign')
        self.save_campaign_button.clicked.connect(self.save_campaign)
        actions.addWidget(self.open_campaign_button); actions.addWidget(self.save_campaign_button)
        self.layout().insertLayout(3, actions)
        self.campaign_name.textChanged.connect(self.persist_draft)
        self.table.itemChanged.connect(self.persist_draft)
        draft = getattr(parent, '_anvil_tool_documents', {}).get('pressure_campaign')
        if draft is not None:
            draft = validate_campaign_draft(draft)
            self.campaign_name.setText(draft['name'])
            self._replace_sources(draft['cases'])
        self._restoring = False
        self.persist_draft()
        self.status.setText('Campaign drafts remember external source folders. Compare replays their evidence; '
                            'Save portable campaign includes all required CFD/FEA files.')

    def _replace_sources(self, sources):
        old = self.table.blockSignals(True)
        try:
            self.table.setRowCount(0)
            self._pins = {str(s['directory']): s.get('evidence_sha256') for s in sources}
            # Direct population also works while an open/save task is completing.
            for source in sources:
                row = self.table.rowCount(); self.table.insertRow(row)
                self.table.setItem(row, 0, Q.QTableWidgetItem(source['label']))
                item = Q.QTableWidgetItem(source['directory'])
                item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
                self.table.setItem(row, 1, item)
        finally:
            self.table.blockSignals(old)

    def campaign_sources(self):
        sources = []
        for row in range(self.table.rowCount()):
            label, path = self.table.item(row, 0), self.table.item(row, 1)
            directory = path.text() if path is not None else ''
            sources.append(dict(label=label.text() if label is not None else '', directory=directory,
                                evidence_sha256=self._pins.get(directory)))
        return sources

    def persist_draft(self, *_):
        if self._restoring: return
        draft = validate_campaign_draft(dict(format='anvil-pressure-campaign-draft', schema_version=1,
            name=self.campaign_name.text(), cases=self.campaign_sources()))
        parent = self.parent()
        documents = getattr(parent, '_anvil_tool_documents', None)
        if documents is None:
            documents = {}; parent._anvil_tool_documents = documents
        documents['pressure_campaign'] = draft

    def add_source(self, label, directory):
        if self.busy: return
        super().add_source(label, directory)
        self.persist_draft()

    def remove_runs(self):
        super().remove_runs()
        paths = {s['directory'] for s in self.campaign_sources()}
        self._pins = {path: pin for path, pin in self._pins.items() if path in paths}
        self.persist_draft()

    def open_campaign(self):
        if self.busy: return
        folder = Q.QFileDialog.getExistingDirectory(self, 'Open a retained pressure campaign')
        if folder: self.start('open-campaign', [], output=folder)

    def save_campaign(self):
        if self.busy: return
        output = Q.QFileDialog.getExistingDirectory(self, 'Choose a folder for the portable campaign')
        if output: self.start('save-campaign', self.campaign_sources(), output=output)

    def start(self, action, sources, pins=None, output=None):
        if action == 'compare': sources = self.campaign_sources()
        self.busy = True; self.cancel_event.clear()
        self.table.setEnabled(False); self.campaign_name.setEnabled(False)
        for button in (self.add_button, self.remove_button, self.compare_button, self.export_button,
                       self.open_campaign_button, self.save_campaign_button): button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText('Checking campaign sources and retained CFD/FEA evidence…')
        name, messages, cancel = self.campaign_name.text(), self.messages, self.cancel_event
        start_background(lambda: campaign_worker(action, sources, pins, output, name, messages, cancel))

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except queue.Empty: return
        self.campaign_name.setEnabled(True)
        self.open_campaign_button.setEnabled(True); self.save_campaign_button.setEnabled(True)
        if not error and not self.cancel_event.is_set() and not self._closing and action != 'export':
            self._restoring = True
            try:
                if action in {'open-campaign', 'save-campaign'}:
                    self.campaign_name.setText(value['campaign_name'])
                self._replace_sources(value['campaign_sources'])
            finally:
                self._restoring = False
            self.persist_draft()
        self.messages.put(('compare' if action in {'open-campaign', 'save-campaign'} else action, value, error))
        super().poll()
        if not error and not self.cancel_event.is_set() and not self._closing:
            if action in {'open-campaign', 'save-campaign'}:
                self.status.setText(f"Verified portable campaign: {value['campaign_directory']}")

    def done(self, result):
        if not self.busy: self.persist_draft()
        super().done(result)
