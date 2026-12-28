"""Read-only comparison of verified WHISPER-to-ANVIL pressure cases."""
import queue
import threading

from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .background import start_background
from .pressure_envelopes import compare_pressure_cases, export_pressure_envelope, MAX_CASES
from .solid_scene import surface_grid

FIELDS = {
    'Maximum displacement [m]': ('displacement_m', False),
    'Maximum nodal von Mises [Pa]': ('nodal_von_mises_pa', False),
    'Maximum integration-point von Mises [Pa]': ('element_peak_von_mises_pa', False),
    'Governing displacement case': ('displacement_m', True),
    'Governing nodal stress case': ('nodal_von_mises_pa', True),
    'Governing integration-point stress case': ('element_peak_von_mises_pa', True),
}


def envelope_worker(action, sources, pins, output, messages, cancel_event):
    def checkpoint():
        if cancel_event.is_set():
            raise InterruptedError('Pressure case comparison canceled.')
    try:
        value = (compare_pressure_cases(sources, checkpoint=checkpoint) if action == 'compare' else
                 export_pressure_envelope(sources, output, expected_pins=pins, checkpoint=checkpoint))
        messages.put((action, value, None))
    except Exception as exc:
        messages.put((action, None, exc))


class PressureEnvelopeDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Compare CFD pressure cases')
        self.resize(1200, 800)
        self.busy = False
        self._closing = False
        self.comparison = self.grid = None
        self.messages = queue.Queue()
        self.cancel_event = threading.Event()
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Add verified CFD-to-FEA runs on the same mesh and material. '
                       'Compare scalar maxima and identify the case that governs each location.')
        note.setWordWrap(True); layout.addWidget(note)
        self.table = Q.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(['Case label', 'Verified pressure run'])
        self.table.horizontalHeader().setSectionResizeMode(1, Q.QHeaderView.Stretch)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectRows)
        self.table.setMaximumHeight(180)
        self.table.itemChanged.connect(self.invalidate)
        layout.addWidget(self.table)
        controls = Q.QHBoxLayout(); layout.addLayout(controls)
        self.add_button = Q.QPushButton('Add run'); self.add_button.clicked.connect(self.add_run)
        self.remove_button = Q.QPushButton('Remove selected'); self.remove_button.clicked.connect(self.remove_runs)
        self.compare_button = Q.QPushButton('Compare cases'); self.compare_button.clicked.connect(self.begin_compare)
        self.export_button = Q.QPushButton('Export envelope'); self.export_button.clicked.connect(self.begin_export)
        self.export_button.setEnabled(False)
        self.cancel_button = Q.QPushButton('Cancel task'); self.cancel_button.clicked.connect(self.cancel_task)
        self.cancel_button.setEnabled(False)
        for button in (self.add_button, self.remove_button, self.compare_button, self.export_button, self.cancel_button):
            controls.addWidget(button)
        self.field = Q.QComboBox(); self.field.addItems(FIELDS)
        self.field.currentTextChanged.connect(self.redraw); layout.addWidget(self.field)
        split = Q.QSplitter(QtCore.Qt.Vertical); layout.addWidget(split, 1)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        self.plotter.set_background('#101010'); split.addWidget(self.plotter.interactor)
        self.details = Q.QPlainTextEdit(); self.details.setReadOnly(True); split.addWidget(self.details)
        split.setSizes([450, 150])
        self.status = Q.QLabel('Select 2 to 16 retained pressure runs. Original cases remain unchanged.')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(100)

    def invalidate(self, *_):
        self.comparison = self.grid = None
        self.export_button.setEnabled(False)
        self.details.clear(); self.plotter.clear()
        self.status.setText('Selection changed. Compare the cases to refresh the envelope.')

    def add_source(self, label, directory):
        if self.busy or self.table.rowCount() >= MAX_CASES:
            return
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, Q.QTableWidgetItem(label))
        item = Q.QTableWidgetItem(str(directory)); item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
        self.table.setItem(row, 1, item)

    def add_run(self):
        if self.table.rowCount() >= MAX_CASES:
            self.status.setText(f'A comparison supports at most {MAX_CASES} cases.'); return
        directory = Q.QFileDialog.getExistingDirectory(self, 'Select a verified CFD-to-FEA run')
        if directory: self.add_source(f'Case {self.table.rowCount()+1}', directory)

    def remove_runs(self):
        for row in sorted({item.row() for item in self.table.selectedItems()}, reverse=True):
            self.table.removeRow(row)
        self.invalidate()

    def sources(self):
        return [dict(label=self.table.item(row, 0).text(), directory=self.table.item(row, 1).text())
                for row in range(self.table.rowCount())]

    def begin_compare(self):
        if self.busy: return
        self.invalidate()
        self.start('compare', self.sources())

    def begin_export(self):
        if self.busy or self.comparison is None: return
        output = Q.QFileDialog.getExistingDirectory(self, 'Choose envelope report folder')
        if output:
            self.start('export', self.comparison['sources'], self.comparison['pins'], output)

    def start(self, action, sources, pins=None, output=None):
        self.busy = True; self.cancel_event.clear()
        self.table.setEnabled(False)
        for button in (self.add_button, self.remove_button, self.compare_button, self.export_button):
            button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText('Replaying CFD, pressure transfer and structural checks for every case…')
        # Capture computation inputs only. No widget or bound method enters the worker.
        messages, cancel = self.messages, self.cancel_event
        start_background(lambda: envelope_worker(action, sources, pins, output, messages, cancel))

    def cancel_task(self):
        self.cancel_event.set()
        self.status.setText('Cancel requested. Waiting for the current replay checkpoint…')

    def poll(self):
        try: action, value, error = self.messages.get_nowait()
        except queue.Empty: return
        self.busy = False
        self.table.setEnabled(True)
        for button in (self.add_button, self.remove_button, self.compare_button): button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._closing:
            self.reject(); return
        if self.cancel_event.is_set() or error:
            self.invalidate()
            self.status.setText(str(error or 'Canceled. Any completed export remains on disk.'))
            return
        if action == 'export':
            self.export_button.setEnabled(True)
            self.status.setText(f'Exported envelope and source ledger: {value}')
            return
        self.comparison = value
        self.grid = surface_grid(value['mesh'])
        self.export_button.setEnabled(True)
        lines = [value['scope'], 'Undeformed geometry; averaged nodal stress and unaveraged integration-point peaks are separate.',
                 'Case IDs below match the governing-case fields and CSV exports.']
        for case in value['cases']:
            maxima = case['maxima']
            lines.extend([f"{case['index']}: {case['label']} | max displacement {maxima['displacement_m']:.6g} m | "
                          f"peak integration-point stress {maxima['element_peak_von_mises_pa']:.6g} Pa | "
                          f"{case['support_count']} restraints",
                          f"  CFD run: {case['source_run_id']} | opposing pressure: {case['reference_pressure_pa']:g} Pa",
                          f"  Archive: {case['directory']}"])
        self.details.setPlainText('\n'.join(lines))
        self.redraw()
        self.status.setText('All cases replayed successfully. Export rechecks the reviewed source identities.')

    def redraw(self, *_):
        if self.comparison is None or self.grid is None: return
        name, cases = FIELDS[self.field.currentText()]
        values = self.comparison['governing' if cases else 'fields'][name]
        if name.startswith('element_'):
            self.grid.cell_data['Envelope'] = values[self.grid.cell_data['solid_element_id']]
            preference = 'cell'
            if 'Envelope' in self.grid.point_data: del self.grid.point_data['Envelope']
        else:
            self.grid.point_data['Envelope'] = values
            preference = 'point'
            if 'Envelope' in self.grid.cell_data: del self.grid.cell_data['Envelope']
        self.plotter.clear()
        options = dict(cmap='tab20', n_colors=len(self.comparison['cases']),
                       clim=(.5, len(self.comparison['cases'])+.5), interpolate_before_map=False,
                       annotations={c['index']: c['label'] for c in self.comparison['cases']}) if cases else dict(cmap='turbo')
        self.plotter.add_mesh(self.grid, scalars='Envelope', preference=preference,
            scalar_bar_args={'title': self.field.currentText(), 'color': 'white',
                             'title_font_size': 12, 'label_font_size': 10, 'n_labels': 4,
                             'position_x': .14, 'position_y': .03, 'width': .72, 'height': .1}, **options)
        self.plotter.view_isometric(); self.plotter.reset_camera(); self.plotter.render()

    def done(self, result):
        if self.busy:
            self._closing = True; self.cancel_task(); return
        self.timer.stop(); self.plotter.close(); super().done(result)

    def reject(self): self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy:
            self._closing = True; self.cancel_task(); event.ignore()
        else:
            self.done(Q.QDialog.Rejected); event.accept()
