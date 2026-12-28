"""Modal authoring and independently replayed review of curved shell assemblies."""
import json
import os
import queue
import threading
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from pyvistaqt import QtInteractor

from .airframe_shell_models import (
    AIRFRAME_SHELL_DRAFT_DEFAULTS, validate_airframe_shell_document,
    case_from_airframe_shell_document,
)
from .airframe_shell_native import (
    solve_airframe_shell, read_airframe_shell_run, render_airframe_shell_deck,
)
from .background import start_background
from .shell_ui import shell_grid


LABELS = dict(
    name='Assembly name', configuration='Configuration', length='Length [m]',
    width='Skin arc width [m]', radius='Skin radius [m]', depth='Web depth [m]',
    skin_thickness='Skin thickness [m]', web_thickness='Web thickness [m]',
    nx='Elements along length', ny='Elements across skin', nz='Elements through web depth',
    E='Skin Young modulus [Pa]', nu='Skin Poisson ratio',
    web_E='Web Young modulus [Pa]', web_nu='Web Poisson ratio',
    pressure='Skin pressure opposite normal [Pa]', tip='Total skin tip force X, Y, Z [N]',
    origin='Origin X, Y, Z [m]', axis_x='Length direction X, Y, Z',
    axis_y='Crown tangent direction X, Y, Z',
)
PATCH_FIELD = 'Structural patch'
RESULT_FIELDS = ['Displacement [m]', 'Peak integration-point von Mises [Pa]']
MAX_DRAFT_BYTES = 512 * 1024  # Includes escaped UTF-16 pairs in all bounded fields.


def airframe_shell_grid(case, result=None, scale=1.):
    """Keep the S8 midsurface curvature and element ownership visible."""
    grid = shell_grid(case, result, scale)
    owners = np.empty(len(case.quads), dtype=int)
    for index, patch in enumerate(case.patches):
        owners[patch.elements] = index
    grid.cell_data[PATCH_FIELD] = np.repeat(owners, 8)
    return grid


def common_patch_nodes(case):
    """Return actual common IDs, without creating geometric ties in the view."""
    memberships = {}
    for patch in case.patches:
        for node in {node for element in patch.elements for node in case.quads[element]}:
            memberships[node] = memberships.get(node, 0) + 1
    return np.asarray(sorted(node for node, count in memberships.items() if count > 1), dtype=int)


def airframe_shell_worker(action, data, output, executable, messages, cancel):
    def checkpoint():
        if cancel.is_set():
            raise InterruptedError('Airframe shell task canceled.')
    try:
        checkpoint()
        if action == 'solve':
            case = case_from_airframe_shell_document(data)
            checkpoint()
            directory = solve_airframe_shell(case, output, executable=executable or None, cancel_event=cancel)
        elif action == 'review':
            directory = Path(data)
        else:
            raise ValueError('Unknown airframe shell task.')
        checkpoint()
        value = read_airframe_shell_run(directory, checkpoint=checkpoint)
        checkpoint()
        messages.put((value, None))
    except Exception as exc:
        messages.put((None, exc))


class AirframeShellDialog(Q.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('ANVIL | Curved and joined airframe shells')
        self.resize(1260, 850)
        self.busy = self._closing = self._closed = False
        self.loaded = self.case = None
        self.messages = queue.Queue()
        self.cancel_event = threading.Event()
        initial = getattr(parent, '_anvil_tool_documents', {}).get(
            'airframe_shell', dict(format='anvil-airframe-shell-draft', version=1,
                                   fields=AIRFRAME_SHELL_DRAFT_DEFAULTS.copy()))
        initial = validate_airframe_shell_document(initial)
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel('Author a cylindrical skin with common-node rib or spar joints. '
                       'Each named patch has its own isotropic material and thickness. '
                       'Native checks cover the expanded 3D elements; this is a small-displacement elastic analysis.')
        note.setWordWrap(True)
        layout.addWidget(note)
        split = Q.QSplitter()
        layout.addWidget(split, 1)
        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        self.fields = {}
        for key, label in LABELS.items():
            field = Q.QLineEdit(initial['fields'][key])
            # Qt counts UTF-16 code units; the document counts Python Unicode
            # characters. Permit 1024 astral characters, then trim by Python
            # length in edited() so valid drafts never lose surrogate pairs.
            field.setMaxLength(2048)
            self.fields[key] = field
            form.addRow(label, field)
            field.textChanged.connect(self.edited)
        self.fields['configuration'].setToolTip('curved_skin, skin_spar, skin_rib, or skin_rib_spar')
        self.fields['configuration'].setCompleter(Q.QCompleter(
            ['curved_skin', 'skin_spar', 'skin_rib', 'skin_rib_spar'], self))
        self.executable = Q.QLineEdit(os.environ.get('ANVIL_CALCULIX_EXECUTABLE', ''))
        if not self.executable.text() and hasattr(parent, 'inputs') and 'executable' in parent.inputs:
            self.executable.setText(parent.value('executable'))
        form.addRow('CalculiX 2.23 executable', self.executable)
        choose = Q.QPushButton('Choose CalculiX')
        choose.clicked.connect(self.choose_solver)
        form.addRow(choose)
        self.output = Q.QLineEdit(str(Path('runs').resolve()))
        form.addRow('Retained runs folder', self.output)
        scroll = Q.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(setup)
        scroll.setMinimumWidth(385)
        split.addWidget(scroll)
        self.setup = setup
        right = Q.QWidget()
        right_layout = Q.QVBoxLayout(right)
        split.addWidget(right)
        top = Q.QHBoxLayout()
        right_layout.addLayout(top)
        self.field = Q.QComboBox()
        self.field.addItems([PATCH_FIELD, *RESULT_FIELDS])
        self.field.currentTextChanged.connect(self.redraw)
        top.addWidget(self.field)
        top.addWidget(Q.QLabel('Deformation scale'))
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 10000)
        self.scale.setDecimals(2)
        self.scale.setValue(1)
        self.scale.valueChanged.connect(self.redraw)
        top.addWidget(self.scale)
        self.show_joints = Q.QCheckBox('Common patch nodes')
        self.show_joints.setChecked(True)
        self.show_joints.toggled.connect(self.redraw)
        top.addWidget(self.show_joints)
        self.plotter = QtInteractor(right, auto_update=False, multi_samples=0)
        self.plotter.set_background('#101010')
        right_layout.addWidget(self.plotter.interactor, 3)
        self.details = Q.QPlainTextEdit()
        self.details.setReadOnly(True)
        right_layout.addWidget(self.details, 1)
        buttons = Q.QHBoxLayout()
        layout.addLayout(buttons)
        self.actions = []
        for label, slot in [('Preview assembly', self.preview), ('Save draft', self.save_draft),
                            ('Open draft', self.open_draft), ('Export input', self.export_input),
                            ('Run shell analysis', self.run), ('Review shell run', self.review)]:
            button = Q.QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
            self.actions.append(button)
        self.cancel_button = Q.QPushButton('Cancel task')
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_task)
        buttons.addWidget(self.cancel_button)
        self.status = Q.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self.remember()
        self.preview()

    def document(self):
        return validate_airframe_shell_document(dict(format='anvil-airframe-shell-draft', version=1,
            fields={key: field.text() for key, field in self.fields.items()}))

    def remember(self):
        parent = self.parent()
        if not hasattr(parent, '_anvil_tool_documents'):
            parent._anvil_tool_documents = {}
        parent._anvil_tool_documents['airframe_shell'] = self.document()

    def clear_result(self):
        self.case = self.loaded = None
        self.plotter.clear()
        self.details.clear()

    def edited(self, *_):
        for field in self.fields.values():
            if len(field.text()) > 1024:
                with QtCore.QSignalBlocker(field):
                    field.setText(field.text()[:1024])
        self.remember()
        self.clear_result()
        self.status.setText('Draft changed. Preview or solve to refresh results.')

    def choose_solver(self):
        value, _ = Q.QFileDialog.getOpenFileName(self, 'Select CalculiX 2.23 executable')
        if value:
            self.executable.setText(value)

    @staticmethod
    def describe(case):
        lines = [f'{len(case.nodes)} nodes / {len(case.quads)} S8 elements',
                 f'{len(case.clamped_nodes)} fully clamped nodes; {len(common_patch_nodes(case))} common patch nodes.']
        lines += [f'{patch.name} ({patch.role}): {len(patch.elements)} elements, thickness={patch.thickness_m:g} m, '
                  f'E={patch.material.young_modulus_pa:g} Pa, nu={patch.material.poisson_ratio:g}' for patch in case.patches]
        return '\n'.join(lines)

    def preview(self):
        if self.busy:
            return
        try:
            case = case_from_airframe_shell_document(self.document())
            self.case, self.loaded = case, None
            self.redraw()
            self.details.setPlainText(self.describe(case) + '\nThe view shows quadratic midsurfaces. '
                'Amber points are shared node IDs in distinct named patches. '
                'Integration-point bending stresses require a verified native solve.')
            self.status.setText('Assembly input validated. Native analysis and physical checks have not run.')
        except Exception as exc:
            self.clear_result()
            self.status.setText(str(exc))

    def save_draft(self):
        path, _ = Q.QFileDialog.getSaveFileName(self, 'Save airframe shell draft', 'airframe-shell.json', 'JSON (*.json)')
        if not path:
            return
        try:
            data = json.dumps(self.document(), indent=2).encode('utf-8')
            file = QtCore.QSaveFile(path)
            if not file.open(QtCore.QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
                raise OSError('Airframe shell draft could not be saved.')
            self.status.setText('Airframe shell draft saved, including incomplete fields.')
        except Exception as exc:
            self.status.setText(str(exc))

    def open_draft(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, 'Open airframe shell draft', '', 'JSON (*.json)')
        if not path:
            return
        try:
            with Path(path).open('rb') as stream:
                raw = stream.read(MAX_DRAFT_BYTES + 1)
            if len(raw) > MAX_DRAFT_BYTES:
                raise ValueError('Airframe shell draft exceeds 512 KiB.')
            document = validate_airframe_shell_document(json.loads(raw))
            for key, value in document['fields'].items():
                with QtCore.QSignalBlocker(self.fields[key]):
                    self.fields[key].setText(value)
            self.edited()
            self.preview()
        except Exception as exc:
            self.status.setText(str(exc))

    def export_input(self):
        try:
            case = case_from_airframe_shell_document(self.document())
            text = render_airframe_shell_deck(case)
            path, _ = Q.QFileDialog.getSaveFileName(self, 'Export CalculiX airframe shell input',
                                                   'airframe-shell.inp', 'CalculiX (*.inp)')
            if path:
                Path(path).write_text(text, encoding='ascii')
                self.status.setText('Exported solver input. Native analysis and physical checks have not run.')
        except Exception as exc:
            self.status.setText(str(exc))

    def run(self):
        if self.busy:
            return
        try:
            case_from_airframe_shell_document(self.document())
        except Exception as exc:
            self.status.setText(str(exc))
            return
        self.start('solve', self.document())

    def review(self):
        if self.busy:
            return
        path = Q.QFileDialog.getExistingDirectory(self, 'Select a checked airframe shell run')
        if path:
            self.start('review', path)

    def start(self, action, data):
        if self.busy or self._closed:
            return
        self.pending_action, self.pending_document = action, self.document()
        self.clear_result()
        self.busy = True
        self.cancel_event.clear()
        self.setup.setEnabled(False)
        for button in self.actions:
            button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText('Running native shell analysis and independent checks.' if action == 'solve'
                            else 'Replaying airframe shell native evidence.')
        output, executable = self.output.text(), self.executable.text()
        messages, cancel = self.messages, self.cancel_event
        start_background(lambda: airframe_shell_worker(action, data, output, executable, messages, cancel))

    def cancel_task(self):
        self.cancel_event.set()
        self.status.setText('Cancellation requested; waiting for the owned task to stop.')

    def poll(self):
        try:
            value, error = self.messages.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        self.setup.setEnabled(True)
        for button in self.actions:
            button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if self._closing:
            self.reject()
            return
        if self.pending_action == 'solve' and self.document() != self.pending_document:
            error = ValueError('Airframe shell draft changed during the solve. Completed evidence remains available for explicit review.')
        if self.cancel_event.is_set() or error:
            self.clear_result()
            self.status.setText(str(error or 'Canceled. Any completed archive remains available for explicit review.'))
            return
        try:
            result = value['result']
            if result.get('passed') is not True:
                raise ValueError('Airframe shell result did not pass independent checks.')
            self.loaded, self.case = value, value['case']
            self.redraw()
            self.details.setPlainText(str(value['directory']) + '\n' + self.describe(self.case)
                + '\n' + result['scope'] + '\n\n'
                + '\n'.join(f'{key}: {number:.6g}' for key, number in result['checks'].items())
                + '\n\nPrinted-displacement precision: ' + json.dumps(result['precision_diagnostics']))
        except Exception as exc:
            self.clear_result()
            self.status.setText(str(exc))
            return
        self.status.setText('Verified archived result displayed. Draft inputs at left remain unchanged.'
            if self.pending_action == 'review' else 'Native shell evidence and physical checks passed for the current draft.')

    def redraw(self, *_):
        if self.case is None:
            return
        result = self.loaded['result'] if self.loaded else None
        grid = airframe_shell_grid(self.case, result, self.scale.value())
        self.plotter.clear()
        label = self.field.currentText() if result else PATCH_FIELD
        bar = dict(title=label, title_font_size=12, label_font_size=10, color='white',
                   height=.12, position_y=.02, position_x=.1, width=.8)
        if label == PATCH_FIELD:
            self.plotter.add_mesh(grid, scalars=label, preference='cell', cmap='Set2',
                categories=True, clim=(-.5, len(self.case.patches)-.5), show_edges=True,
                annotations={i: patch.name for i, patch in enumerate(self.case.patches)},
                scalar_bar_args={**bar, 'n_labels': 0})
        else:
            self.plotter.add_mesh(grid, scalars=label, cmap='turbo',
                preference='cell' if label.startswith('Peak') else 'point', scalar_bar_args=bar)
        joints = common_patch_nodes(self.case)
        if self.show_joints.isChecked() and len(joints):
            self.plotter.add_points(grid.points[joints], color='#ffca63', point_size=8, render_points_as_spheres=True)
        self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.plotter.render()

    def done(self, result):
        if self._closed:
            return
        if self.busy:
            self._closing = True
            self.cancel_task()
            return
        self.remember()
        self._closed = True
        self.timer.stop()
        self.plotter.close()
        super().done(result)

    def reject(self):
        self.done(Q.QDialog.Rejected)

    def closeEvent(self, event):
        if self.busy:
            self._closing = True
            self.cancel_task()
            event.ignore()
        else:
            self.done(Q.QDialog.Rejected)
            event.accept()
