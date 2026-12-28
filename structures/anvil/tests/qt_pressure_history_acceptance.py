"""Qt pressure-history drafts and late worker cancellation."""
import sys,time
from pathlib import Path
from PySide6 import QtCore, QtWidgets as Q
import anvil.pressure_history_ui as ui

app = Q.QApplication([])
parent = Q.QWidget()
dialog = ui.PressureHistoryDialog(parent)
dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.fields['source'].setText(sys.argv[1])
dialog.analysis.setCurrentIndex(1)
dialog.fields['dt'].setText('unfinished')
saved = parent._anvil_tool_documents['pressure_history']
dialog.close(); app.processEvents()
dialog = ui.PressureHistoryDialog(parent)
assert dialog.fields['dt'].text() == 'unfinished'
assert dialog.preview is None and not dialog.buttons['run'].isEnabled()
dialog.fields['dt'].setText('.001')
assert dialog.settings()['dt_s'] == .001

preview = dict(source_evidence_sha256='a'*64, source_run_id='fixture', pressure_sha256='b'*64,
    request_sha256='c'*64, scaled_force_n=[0,0,1], scaled_moment_nm=[0,0,0], support_count=4)
def instant(action, arguments, messages, cancel): messages.put((action, preview, None))
ui.pressure_history_worker = instant
def wait():
    deadline=time.monotonic()+10
    while dialog.busy:
        app.processEvents(); time.sleep(.01)
        assert time.monotonic()<deadline
dialog.begin_preview(); wait()
assert dialog.preview and dialog.buttons['run'].isEnabled()
dialog.fields['scale'].setText('2')
assert dialog.preview is None and not dialog.buttons['run'].isEnabled()

def delayed(action, arguments, messages, cancel):
    cancel.wait(10)
    messages.put((action, preview, None))
ui.pressure_history_worker = delayed
dialog.begin_preview(); dialog.cancel_task(); wait()
assert dialog.preview is None and not dialog.buttons['run'].isEnabled()
dialog.begin_preview(); dialog.reject(); assert dialog.busy
wait()
assert not dialog.timer.isActive()
assert parent._anvil_tool_documents['pressure_history']['fields']['scale'] == '2'
parent.close(); app.processEvents()
