"""Shell drafting, fields, cancellation and preserved solid workspace."""
import sys,time
from pathlib import Path
if sys.platform=='win32':
    try: import gmsh
    except ImportError: pass
from PySide6 import QtCore,QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
import anvil.shell_ui as ui
from anvil.shell_native import shell_result
from test_shell_panels import tension_patch

app=Q.QApplication([]); window=SolidWorkbench(hosted=True)
window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
window._skyfall_linked_mesh=sentinel=object()
original=window.case
dialog=ui.ShellPanelDialog(window); dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
assert dialog.case is not None
dialog.fields['thickness'].setText('.')
assert window._anvil_tool_documents['shell']['fields']['thickness']=='.'
assert dialog.case is None and dialog.loaded is None
dialog.close()
dialog=ui.ShellPanelDialog(window); dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
assert dialog.fields['thickness'].text()=='.'
assert dialog.case is None
dialog.fields['thickness'].setText('.002'); dialog.preview()
case,native=tension_patch()
loaded=dict(case=case,result=shell_result(case,native),directory=Path(sys.argv[1]))
def wait():
    deadline=time.monotonic()+30
    while dialog.busy:
        app.processEvents(); time.sleep(.01)
        assert time.monotonic()<deadline
original_worker=ui.shell_worker
def worker(action,data,output,executable,messages,cancel): messages.put((loaded,None))
ui.shell_worker=worker
dialog.run(); wait()
assert dialog.loaded is not None,dialog.status.text()
for text in ('Displacement [m]','Peak integration-point von Mises [Pa]'):
    dialog.field.setCurrentText(text); dialog.scale.setValue(20); app.processEvents()
assert window.case is original and window._skyfall_linked_mesh is sentinel
dialog.fields['E'].setText('8e10')
assert dialog.loaded is None

# A programmatic draft edit before completion cannot present old results as current.
dialog.run(); dialog.fields['E'].setText('9e10'); wait()
assert dialog.loaded is None and 'changed during' in dialog.status.text()
def delayed(action,data,output,executable,messages,cancel):
    cancel.wait(10); messages.put((loaded,None))
ui.shell_worker=delayed
dialog.run(); dialog.cancel_task(); wait()
assert dialog.loaded is None
dialog.run(); dialog.reject(); assert dialog.busy; wait()
assert not dialog.timer.isActive()

if len(sys.argv)>2:
    ui.shell_worker=original_worker
    dialog=ui.ShellPanelDialog(window); dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    dialog.start('review',sys.argv[2]); wait()
    assert dialog.loaded is not None,dialog.status.text()
    dialog.field.setCurrentText('Peak integration-point von Mises [Pa]')
    dialog.show(); app.processEvents(); dialog.plotter.render()
    dialog.grab().save(str(Path(sys.argv[1])/'shell-native-ui.png'))
    dialog.close()
assert window.case is original and window._skyfall_linked_mesh is sentinel
window.close(); app.processEvents()
(Path(sys.argv[1])/'shell-ui-passed.txt').write_text('passed')
