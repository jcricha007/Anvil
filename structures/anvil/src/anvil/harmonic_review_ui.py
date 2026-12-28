"""Checked harmonic archive review. No native harmonic solver is invoked."""
import json
import queue
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets as Q

from .background import start_background
from .harmonic_archives import read_harmonic_run
from .harmonic_animation import export_harmonic_cycle
from .harmonic_studies import (
    FIELDS, LIMITS, HarmonicSensitivityRequest, study_harmonic_sensitivity,
    vector_cycle_peak,
)


def compare_archive(directory, report, counts):
    """Bind both sides of computation to the reviewed source, not saved evidence."""
    loaded = read_harmonic_run(directory, expected_report=report)
    plan = HarmonicSensitivityRequest(harmonic=loaded['request'], mode_counts=counts)
    result = study_harmonic_sensitivity(plan, Path(directory) / 'eigen')
    read_harmonic_run(directory, expected_report=report)
    return result


class HarmonicReviewDialog(Q.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Harmonic archive review')
        self.resize(1050, 760)
        self.loaded = None
        self.busy = False
        self.messages = queue.Queue()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Replay-checked modal reconstruction, not native harmonic FEA. Displayed response stays on the archived grid; sensitivity recomputes nested comparison grids separately. Explicit resonance-window editing is CLI-only (ANVIL 045). ' + LIMITS)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.source = Q.QLabel('No archive loaded')
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        self.open_button = Q.QPushButton('Load / replay harmonic archive...')
        self.open_button.clicked.connect(self.choose_archive)
        layout.addWidget(self.open_button)
        form = Q.QFormLayout()
        self.frequency = Q.QComboBox()
        self.quantity = Q.QComboBox()
        for key, unit in FIELDS.items():
            self.quantity.addItem(f'{key} [{unit}]', key)
        self.node = Q.QSpinBox()
        self.node.setMinimum(0)
        self.counts = Q.QLineEdit('1,2,3')
        self.counts.setToolTip('Three increasing mode counts ending at archive mode count; Requires at least 3 source modes and 2-76 coarse frequencies; near-repeated mode splits are refused.')
        form.addRow('Sampled frequency [Hz]', self.frequency)
        form.addRow('Quantity', self.quantity)
        form.addRow('Node (zero-based)', self.node)
        form.addRow('Sensitivity mode counts', self.counts)
        layout.addLayout(form)
        self.sample = Q.QLabel()
        self.sample.setWordWrap(True)
        layout.addWidget(self.sample)
        self.table = Q.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Hz (sampled)', 'Node cycle peak', 'Global cycle peak', 'Peak node (0-based)'])
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.cellClicked.connect(lambda row, column: self.frequency.setCurrentIndex(row))
        self.table.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        row = Q.QHBoxLayout()
        self.compare_button = Q.QPushButton('Recompute local sensitivity')
        self.compare_button.clicked.connect(self.compare)
        self.export_button = Q.QPushButton('Export selected cycle (.pvd)...')
        self.export_button.clicked.connect(self.choose_export)
        row.addWidget(self.compare_button)
        row.addWidget(self.export_button)
        layout.addLayout(row)
        self.evidence = Q.QPlainTextEdit()
        self.evidence.setReadOnly(True)
        layout.addWidget(self.evidence)
        self.status = Q.QLabel('Load a portable harmonic reconstruction archive.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.close_button = Q.QPushButton('Close')
        self.close_button.clicked.connect(self.reject)
        layout.addWidget(self.close_button)
        self.frequency.currentIndexChanged.connect(self.show_sample)
        self.quantity.currentIndexChanged.connect(self.show_sample)
        self.node.valueChanged.connect(self.show_sample)
        self.counts.textChanged.connect(self.evidence.clear)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(50)
        self.controls()

    def controls(self):
        self.open_button.setEnabled(not self.busy)
        self.close_button.setEnabled(not self.busy)
        for widget in (self.frequency, self.quantity, self.node, self.counts,
                       self.compare_button, self.export_button, self.table):
            widget.setEnabled(self.loaded is not None and not self.busy)

    def start(self, kind, operation):
        if self.busy:
            return
        self.busy = True
        self.controls()
        self.status.setText('Working. Close is available when the checked operation finishes.')
        messages = self.messages
        def worker():
            try:
                messages.put((kind, operation(), None))
            except Exception as exc:
                messages.put((kind, None, str(exc)))
        start_background(worker)

    def poll(self):
        try:
            kind, result, error = self.messages.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        if error:
            # Never leave previously reviewed values available after replay fails.
            self.clear_review()
            self.status.setText('Operation refused: ' + error + ' Reload a checked archive to continue.')
        elif kind == 'load':
            self.loaded = result
            request = result['request']
            self.source.setText(str(result['directory']) + '\nSnapshot: ' + result['report']['request_sha256'])
            self.frequency.clear()
            self.frequency.addItems([format(f, '.12g') for f in request.frequencies_hz])
            self.node.setMaximum(len(request.case.mesh.nodes)-1)
            self.counts.setText(f'1,{max(2, request.modes//2)},{request.modes}')
            self.show_sample()
            self.status.setText('Archive replayed. Displayed peaks are sampled-frequency values only.')
        elif kind == 'compare':
            self.evidence.setPlainText(json.dumps(result, indent=2, allow_nan=False))
            summary = '; '.join(edge['kind'] + ': ' + ('PASS' if edge['passed'] else 'FAIL') for edge in result['edges'] if edge['acceptance'])
            self.status.setText(summary + '. ' + LIMITS)
        elif kind == 'export':
            self.status.setText('Exported: ' + str(result) + '. Keep its sibling frames directory. ParaView GUI validation has not been performed.')
        self.controls()

    def clear_review(self):
        self.loaded = None
        self.frequency.clear()
        self.node.setValue(0)
        self.table.setRowCount(0)
        self.sample.clear()
        self.evidence.clear()
        self.source.setText('No archive loaded')

    def choose_archive(self):
        path = Q.QFileDialog.getExistingDirectory(self, 'Choose harmonic reconstruction archive')
        if path:
            self.load_archive(path)

    def load_archive(self, path):
        if self.busy:
            return
        self.clear_review()
        self.start('load', lambda: read_harmonic_run(path))

    def show_sample(self, *_):
        if self.loaded is None or self.frequency.currentIndex() < 0:
            return
        index, node = self.frequency.currentIndex(), self.node.value()
        key = self.quantity.currentData()
        values = self.loaded['result'][key]
        peaks = vector_cycle_peak(values)['amplitude']
        self.table.setRowCount(len(peaks))
        for i, hz in enumerate(self.loaded['request'].frequencies_hz):
            worst = int(np.argmax(peaks[i]))
            for j, value in enumerate((hz, peaks[i, node], peaks[i, worst], worst)):
                self.table.setItem(i, j, Q.QTableWidgetItem(format(value, '.8g')))
        self.table.selectRow(index)
        parts = ', '.join(f'{axis}: {z.real:.6g} {z.imag:+.6g}i' for axis, z in zip('XYZ', values[index, node]))
        self.sample.setText(f'Node {node} component phasors [{FIELDS[key]}]: {parts}. Common-cycle vector peak: {peaks[index, node]:.6g}. Convention: real(z exp(+i omega t)).')

    def compare(self):
        if self.busy or self.loaded is None:
            return
        try:
            counts = [int(v.strip()) for v in self.counts.text().split(',')]
            HarmonicSensitivityRequest(harmonic=self.loaded['request'], mode_counts=counts)
        except ValueError as exc:
            self.evidence.clear()
            self.status.setText(str(exc))
            return
        directory, report = self.loaded['directory'], self.loaded['report']
        self.evidence.clear()
        self.start('compare', lambda: compare_archive(directory, report, counts))

    def choose_export(self):
        if self.busy or self.loaded is None:
            return
        path, _ = Q.QFileDialog.getSaveFileName(self, 'New PVD outside source archive', '', 'ParaView collection (*.pvd)')
        if path:
            self.export_cycle(path)

    def export_cycle(self, path):
        if self.busy or self.loaded is None:
            return
        directory, report = self.loaded['directory'], self.loaded['report']
        index = self.frequency.currentIndex()
        self.start('export', lambda: export_harmonic_cycle(directory, path, frequency_index=index, expected_report=report))

    def reject(self):
        if not self.busy:
            super().reject()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)

