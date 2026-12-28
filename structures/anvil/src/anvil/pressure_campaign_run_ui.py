"""Guided batch loading from existing WHISPER sources onto one structural model."""
from pathlib import Path
import queue
import threading

from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .cfd_transfer import _digest
from .pressure_workflow import prepare_case, ALL_EXTERIOR
from .pressure_campaign_runs import (PressureCampaignRequest, prepare_pressure_campaign,
    run_pressure_campaign, validate_campaign_run_draft)


def run_worker(action, arguments, messages):
    def progress(state): messages.put(('progress', state, None))
    try:
        function = prepare_pressure_campaign if action == 'preview' else run_pressure_campaign
        messages.put((action, function(**arguments, progress=progress), None))
    except Exception as exc:
        messages.put((action, None, exc))


class PressureCampaignRunDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Run pressure load campaign')
        self.resize(1120, 760)
        self.busy = False; self._closing = False; self._restoring = True
        self.preview = self.completed = None
        self.messages = queue.Queue(); self.cancel_event = threading.Event()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Use the active mesh, material and restraints. Each condition supplies CFD pressure only; '
            'existing structural loads are excluded. Review captures every pressure source before any solve.')
        note.setWordWrap(True); layout.addWidget(note)
        form = Q.QFormLayout(); layout.addLayout(form)
        self.fields = {}
        for key, label, default, limit in [('name', 'Campaign', 'Pressure load campaign', 120),
                ('distance_mm', 'Projection distance [mm]', '1', 80),
                ('output', 'Retained campaign folder', str(Path('runs').absolute()), 2048),
                ('timeout_s', 'Timeout per FEA case [s]', '600', 80)]:
            field = Q.QLineEdit(default); field.setMaxLength(limit); self.fields[key] = field
            field.textChanged.connect(self.invalidate); form.addRow(label, field)
        self.region = Q.QComboBox(); self.region.addItem(ALL_EXTERIOR)
        self.region.addItems(sorted(parent.mesh.face_regions if parent.mesh else {})); form.addRow('Pressure target', self.region)
        self.mapping = Q.QComboBox()
        for text, value in [('Bounded surface projection', 'projected'), ('Shared quadratic boundary', 'shared-quadratic'),
                            ('Coincident planar patch', 'planar-quadratic')]: self.mapping.addItem(text, value)
        form.addRow('Transfer method', self.mapping)
        self.region.currentIndexChanged.connect(self.invalidate)
        self.mapping.currentIndexChanged.connect(self.invalidate)
        self.table = Q.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Case', 'WHISPER run / capsule / bundle', 'Wall marker', 'Opposing pressure [Pa]', 'Initially converged'])
        self.table.horizontalHeader().setSectionResizeMode(1, Q.QHeaderView.Stretch)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        self.table.itemChanged.connect(self.invalidate); layout.addWidget(self.table, 2)
        class BoundedText(Q.QStyledItemDelegate):
            def createEditor(self, parent, option, index):
                editor = super().createEditor(parent, option, index)
                if hasattr(editor, 'setMaxLength'): editor.setMaxLength({0:80, 1:2048, 2:120, 3:80}.get(index.column(), 80))
                return editor
        self.table.setItemDelegate(BoundedText(self.table))
        buttons = Q.QHBoxLayout(); layout.addLayout(buttons)
        self.add_button = Q.QPushButton('Add WHISPER source'); self.add_button.clicked.connect(self.choose_source)
        self.remove_button = Q.QPushButton('Remove selected'); self.remove_button.clicked.connect(self.remove_rows)
        self.preview_button = Q.QPushButton('Review all pressures'); self.preview_button.clicked.connect(self.begin_preview)
        self.run_button = Q.QPushButton('Run campaign'); self.run_button.clicked.connect(self.begin_run); self.run_button.setEnabled(False)
        self.review_button = Q.QPushButton('View completed campaign'); self.review_button.clicked.connect(self.open_results); self.review_button.setEnabled(False)
        self.cancel_button = Q.QPushButton('Cancel'); self.cancel_button.clicked.connect(self.cancel); self.cancel_button.setEnabled(False)
        self.buttons = [self.add_button, self.remove_button, self.preview_button, self.run_button, self.review_button]
        for button in [*self.buttons, self.cancel_button]: buttons.addWidget(button)
        self.details = Q.QPlainTextEdit(); self.details.setReadOnly(True); layout.addWidget(self.details, 1)
        self.status = Q.QLabel('Add 2–16 existing WHISPER sources. No CFD solver is started here.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)
        draft = getattr(parent, '_anvil_tool_documents', {}).get('pressure_campaign_run')
        if draft is not None:
            draft = validate_campaign_run_draft(draft)
            for key, field in self.fields.items(): field.setText(draft[key])
            if self.region.findText(draft['region']) < 0:
                self.region.addItem(draft['region'])
            self.region.setCurrentText(draft['region'])
            self.mapping.setCurrentIndex(self.mapping.findData(draft['mapping']))
            for row in draft['conditions']: self.add_condition(row)
        self._restoring = False
        self.persist_draft()

    def rows(self):
        output = []
        for row in range(self.table.rowCount()):
            text = lambda col: self.table.item(row, col).text() if self.table.item(row, col) else ''
            output.append(dict(label=text(0), source=text(1), marker=text(2), reference_pressure_pa=text(3),
                allow_initially_converged=self.table.item(row, 4) is not None and
                    self.table.item(row, 4).checkState() == QtCore.Qt.Checked))
        return output

    def persist_draft(self):
        if self._restoring: return
        value = validate_campaign_run_draft(dict(name=self.fields['name'].text(), conditions=self.rows(),
            region=self.region.currentText(), mapping=self.mapping.currentData(),
            **{key: self.fields[key].text() for key in ('distance_mm', 'output', 'timeout_s')}))
        parent = self.parent()
        if not hasattr(parent, '_anvil_tool_documents'): parent._anvil_tool_documents = {}
        parent._anvil_tool_documents['pressure_campaign_run'] = value

    def invalidate(self, *_):
        if self._restoring: return
        self.preview = self.completed = None
        self.run_button.setEnabled(False); self.review_button.setEnabled(False)
        self.details.clear(); self.persist_draft()
        self.status.setText('Inputs changed. Review every pressure source again before running.')
        self.fields['distance_mm'].setEnabled(self.mapping.currentData() == 'projected')

    def add_condition(self, condition):
        if self.table.rowCount() >= 16 or self.busy: return
        old = self.table.blockSignals(True)
        row = self.table.rowCount(); self.table.insertRow(row)
        for column, key in enumerate(('label', 'source', 'marker', 'reference_pressure_pa')):
            self.table.setItem(row, column, Q.QTableWidgetItem(str(condition.get(key, ''))))
        item = Q.QTableWidgetItem(); item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
        item.setCheckState(QtCore.Qt.Checked if condition.get('allow_initially_converged', False) else QtCore.Qt.Unchecked)
        self.table.setItem(row, 4, item); self.table.blockSignals(old)
        self.invalidate()

    def choose_source(self):
        source = Q.QFileDialog.getExistingDirectory(self, 'Select WHISPER run, capsule or pressure bundle')
        if source:
            self.add_condition(dict(label=f'Case {self.table.rowCount()+1}', source=source,
                                    marker='aircraft', reference_pressure_pa='101325'))

    def remove_rows(self):
        for row in sorted({item.row() for item in self.table.selectedItems()}, reverse=True): self.table.removeRow(row)
        self.invalidate()

    def request(self):
        parent = self.parent()
        if parent.mesh is None or parent.geometry_dirty:
            raise ValueError('Prepare an unchanged structural mesh before a pressure campaign.')
        active = parent.active_case()
        case = prepare_case(parent.mesh, material=active.material.model_dump(mode='json'),
            existing_supports=active.supports, name=self.fields['name'].text())
        method = self.mapping.currentData()
        options = (None if method == 'planar-quadratic' else {'method': 'shared-quadratic'}
                   if method == 'shared-quadratic' else {'max_distance_m': float(self.fields['distance_mm'].text())/1000})
        return PressureCampaignRequest(name=self.fields['name'].text(), case=case,
            region=self.region.currentText(), mapping_options=options, conditions=self.rows(),
            timeout_s=float(self.fields['timeout_s'].text()))

    def begin_preview(self):
        if self.busy: return
        try:
            request = self.request()
            output = self.fields['output'].text().strip()
            if not output: raise ValueError('Choose a retained campaign folder.')
        except Exception as exc: self.status.setText(str(exc)); return
        self.invalidate()
        self.start('preview', dict(request=request, output=output, cancel_event=self.cancel_event))

    def begin_run(self):
        if self.busy or self.preview is None: return
        try:
            if _digest(self.request().model_dump(mode='json')) != self.preview['request_sha256']:
                raise ValueError('Structural model or campaign changed after review. Review pressures again.')
        except Exception as exc: self.invalidate(); self.status.setText(str(exc)); return
        parent = self.parent()
        executable = parent.value('executable').strip() if 'executable' in parent.inputs else None
        self.start('run', dict(preview=self.preview['directory'], output=self.fields['output'].text(),
            expected_request_sha256=self.preview['request_sha256'], expected_preview_sha256=self.preview['preview_sha256'],
            executable=executable or None, cancel_event=self.cancel_event))

    def start(self, action, arguments):
        self.busy = True; self.cancel_event.clear()
        self.table.setEnabled(False); self.region.setEnabled(False); self.mapping.setEnabled(False)
        for field in self.fields.values(): field.setEnabled(False)
        for button in self.buttons: button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText('Capturing and checking all CFD conditions…' if action == 'preview' else 'Running native structural cases sequentially…')
        messages = self.messages
        start_background(lambda: run_worker(action, arguments, messages))

    def cancel(self):
        self.cancel_event.set(); self.status.setText('Cancellation requested; completed and failed case evidence is retained.')

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except queue.Empty: return
        if action == 'progress':
            if value['stage'] == 'preview': self.status.setText(f"Verified pressure sources: {value['completed']}/{value['total']}")
            else: self.details.setPlainText('\n'.join(f"{row['label']}: {row['status']}" for row in value['conditions']))
            return
        self.busy = False; self.table.setEnabled(True); self.region.setEnabled(True); self.mapping.setEnabled(True)
        for field in self.fields.values(): field.setEnabled(True)
        for button in (self.add_button, self.remove_button, self.preview_button): button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._closing: self.reject(); return
        if error or self.cancel_event.is_set():
            self.invalidate(); self.status.setText(str(error or 'Canceled. Completed archives remain on disk.')); return
        if action == 'preview':
            self.preview = value; self.run_button.setEnabled(True)
            self.details.setPlainText('\n'.join(f"{row['label']}: force {row['transfer']['target_force_n']} N; "
                f"pressure SHA256 {row['pressure_sha256']}" for row in value['conditions']))
            self.status.setText('Every pressure source and transfer passed. Run the reviewed campaign when ready.')
        else:
            self.completed = value; self.review_button.setEnabled(True); self.run_button.setEnabled(False)
            self.status.setText(f"All cases verified; portable campaign: {value['campaign']}")

    def open_results(self):
        if self.completed is None: return
        from .pressure_campaign_ui import PressureCampaignDialog
        dialog = PressureCampaignDialog(self.parent())
        dialog.start('open-campaign', [], output=self.completed['campaign'])
        dialog.exec()

    def done(self, result):
        if self.busy:
            self._closing = True; self.cancel(); return
        self.persist_draft(); self.timer.stop(); super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy:
            self._closing = True; self.cancel(); event.ignore()
        else: self.done(Q.QDialog.Rejected); event.accept()
