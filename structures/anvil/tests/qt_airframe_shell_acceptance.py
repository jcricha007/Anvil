"""Hidden Qt acceptance: joined surfaces, raw drafts, native replay, and cancellation.

Run this process separately from pytest because it owns a QApplication/VTK context.
Usage: python qt_airframe_shell_acceptance.py OUTPUT [VERIFIED_NATIVE_RUN]
"""
import copy
import json
import queue
import sys
import threading
import time
from pathlib import Path

if sys.platform == 'win32':
    import gmsh  # Load native dependencies before Qt/VTK.
    import pyccx
import numpy as np
from PySide6 import QtCore, QtWidgets as Q

from anvil.solid_qt_ui import SolidWorkbench
import anvil.airframe_shell_ui as ui


def main(output, native_run=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    app = Q.QApplication.instance() or Q.QApplication([])
    window = SolidWorkbench(hosted=True)
    window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    original_case = window.case
    window._skyfall_linked_mesh = sentinel = object()
    window._anvil_tool_documents = {'preserved': {'note': 'another tool'}}
    dialog = ui.AirframeShellDialog(window)
    dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    assert dialog.case is not None, dialog.status.text()
    case = dialog.case
    assert {p.role for p in case.patches} == {'skin', 'spar'}
    assert len(ui.common_patch_nodes(case)) > 0
    grid = ui.airframe_shell_grid(case)
    assert grid.n_cells == len(case.quads) * 8
    assert set(grid.cell_data[ui.PATCH_FIELD]) == {0, 1}
    assert np.ptp(np.asarray(case.nodes)[:, 2]) > 0
    assert 'skin' in dialog.details.toPlainText() and 'spar' in dialog.details.toPlainText()

    dialog.fields['skin_thickness'].setText('.')
    assert window._anvil_tool_documents['airframe_shell']['fields']['skin_thickness'] == '.'
    assert dialog.case is None and dialog.loaded is None
    original_get_save = Q.QFileDialog.getSaveFileName
    Q.QFileDialog.getSaveFileName = lambda *args, **kwargs: (str(output / 'airframe-draft.json'), '')
    try:
        dialog.save_draft()
    finally:
        Q.QFileDialog.getSaveFileName = original_get_save
    assert json.loads((output / 'airframe-draft.json').read_text())['fields']['skin_thickness'] == '.'
    dialog.close()
    assert not dialog.timer.isActive()
    dialog = ui.AirframeShellDialog(window)
    dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    assert dialog.fields['skin_thickness'].text() == '.' and dialog.case is None
    dialog.fields['skin_thickness'].setText('.002')
    dialog.preview()
    assert dialog.case is not None, dialog.status.text()

    # Invalid imports leave every raw authoring field untouched.
    before = copy.deepcopy(dialog.document())
    (output / 'invalid-airframe.json').write_text('{"format": "wrong"}')
    original_get_open = Q.QFileDialog.getOpenFileName
    Q.QFileDialog.getOpenFileName = lambda *args, **kwargs: (str(output / 'invalid-airframe.json'), '')
    try:
        dialog.open_draft()
    finally:
        Q.QFileDialog.getOpenFileName = original_get_open
    assert dialog.document() == before

    # The file budget includes escaped Unicode in every bounded raw field.
    unicode_draft = copy.deepcopy(before)
    unicode_draft['fields'] = {key: '\U0001f680' * 1024 for key in before['fields']}
    (output / 'unicode-airframe.json').write_text(json.dumps(unicode_draft), encoding='utf-8')
    assert (output / 'unicode-airframe.json').stat().st_size > 128 * 1024
    Q.QFileDialog.getOpenFileName = lambda *args, **kwargs: (str(output / 'unicode-airframe.json'), '')
    try:
        dialog.open_draft()
    finally:
        Q.QFileDialog.getOpenFileName = original_get_open
    assert dialog.document() == unicode_draft and dialog.case is None
    for key, value in before['fields'].items():
        with QtCore.QSignalBlocker(dialog.fields[key]):
            dialog.fields[key].setText(value)
    dialog.edited()
    dialog.preview()
    assert dialog.case is not None, dialog.status.text()

    # This fixture tests presentation only. Actual native replay is tested below
    # when a verified archive is supplied; fake results never call a solver.
    result = dict(passed=True, displacement_m=np.zeros((len(case.nodes), 3)).tolist(),
                  element_peak_von_mises_pa=np.arange(len(case.quads)).tolist(),
                  checks={'presentation_fixture': 0.}, scope='UI fixture only', precision_diagnostics={})
    loaded = dict(case=case, result=result, directory=output)

    def wait():
        deadline = time.monotonic() + 30
        while dialog.busy:
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic() < deadline

    real_worker = ui.airframe_shell_worker
    def worker(action, data, folder, executable, messages, cancel):
        messages.put((loaded, None))
    ui.airframe_shell_worker = worker
    dialog.run()
    wait()
    assert dialog.loaded is loaded, dialog.status.text()
    for field in (ui.PATCH_FIELD, *ui.RESULT_FIELDS):
        dialog.field.setCurrentText(field)
        dialog.scale.setValue(20)
        dialog.show_joints.setChecked(False)
        dialog.show_joints.setChecked(True)
        app.processEvents()
    assert window.case is original_case and window._skyfall_linked_mesh is sentinel

    # Review shows source metadata, preserving the separate authoring draft.
    dialog.fields['E'].setText('8e10')
    assert dialog.loaded is None
    before = copy.deepcopy(dialog.document())
    dialog.start('review', output)
    wait()
    assert dialog.loaded is loaded and dialog.document() == before
    assert 'Draft inputs at left remain unchanged' in dialog.status.text()

    # Programmatic edits are blocked from acquiring results for an old draft.
    dialog.run()
    dialog.fields['E'].setText('9e10')
    wait()
    assert dialog.loaded is None and 'changed during' in dialog.status.text()

    def delayed(action, data, folder, executable, messages, cancel):
        cancel.wait(10)
        messages.put((loaded, None))
    ui.airframe_shell_worker = delayed
    dialog.run()
    assert dialog.busy and not dialog.setup.isEnabled() and dialog.cancel_button.isEnabled()
    dialog.cancel_task()
    wait()
    assert dialog.loaded is None and dialog.setup.isEnabled()
    dialog.run()
    dialog.reject()
    assert dialog.busy
    wait()
    assert dialog._closed and not dialog.timer.isActive() and dialog.loaded is None
    assert window._anvil_tool_documents['preserved'] == {'note': 'another tool'}

    # A canceled worker must not start parsing or launching native work.
    ui.airframe_shell_worker = real_worker
    cancel = threading.Event()
    cancel.set()
    messages = queue.Queue()
    real_worker('solve', {}, output, '', messages, cancel)
    value, error = messages.get_nowait()
    assert value is None and isinstance(error, InterruptedError)

    if native_run:
        dialog = ui.AirframeShellDialog(window)
        dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        before = copy.deepcopy(dialog.document())
        dialog.start('review', native_run)
        wait()
        assert dialog.loaded is not None, dialog.status.text()
        assert dialog.loaded['result']['passed'] is True
        assert dialog.document() == before
        dialog.field.setCurrentText('Peak integration-point von Mises [Pa]')
        dialog.show()
        app.processEvents()
        dialog.plotter.render()
        assert dialog.grab().save(str(output / 'airframe-shell-native-ui.png'))
        dialog.close()
    assert window.case is original_case and window._skyfall_linked_mesh is sentinel
    window.close()
    app.processEvents()
    (output / 'airframe-shell-ui-passed.txt').write_text('passed\n')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
