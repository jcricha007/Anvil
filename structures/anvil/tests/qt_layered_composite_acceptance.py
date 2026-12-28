"""Hidden modal authoring, all-ply IP browsing, stale results, cancellation, replay."""
import sys,time
from pathlib import Path
if sys.platform=='win32':
    import gmsh,pyccx
from PySide6 import QtCore,QtWidgets as Q
import anvil.layered_composite_ui as ui
from anvil.layered_composite_native import layered_composite_result
from test_layered_composite_fe import exact_patch

app=Q.QApplication([]);parent=Q.QWidget();parent.case=sentinel=object();parent._anvil_tool_documents={}
parent.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog=ui.LayeredCompositeDialog(parent);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
original=dialog.document();dialog.editor.setPlainText('{"plies": [')
assert parent._anvil_tool_documents['layered_composite']['request_json']=='{"plies": ['
dialog.close();dialog=ui.LayeredCompositeDialog(parent);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
assert dialog.editor.toPlainText()=='{"plies": ['
dialog.editor.setPlainText(original['request_json'])
case,native=exact_patch();loaded=dict(case=case,result=layered_composite_result(case,native),directory=Path(sys.argv[1]))
worker=ui.layered_composite_worker
ui.layered_composite_worker=lambda action,data,output,executable,messages,cancel:messages.put((loaded,None))
def wait():
    deadline=time.monotonic()+30
    while dialog.busy:
        app.processEvents();time.sleep(.01);assert time.monotonic()<deadline
dialog.run();wait();assert dialog.loaded is loaded,dialog.status.text()
for field in ('Ply index','Displacement [m]'):
    dialog.field.setCurrentText(field);dialog.scale.setValue(10);app.processEvents()
dialog.selected_only.setChecked(True)
dialog.ply.setCurrentIndex(1);assert dialog.table.rowCount()==27
assert dialog.table.item(0,0).text()=='2'
assert parent.case is sentinel
dialog.run();dialog.editor.setPlainText(original['request_json']+' ');wait()
assert dialog.loaded is None and 'changed during' in dialog.status.text()
def delayed(action,data,output,executable,messages,cancel):
    cancel.wait(10);messages.put((loaded,None))
ui.layered_composite_worker=delayed
dialog.run();dialog.cancel_task();wait();assert dialog.loaded is None
dialog.run();dialog.reject();assert dialog.busy;wait();assert not dialog.timer.isActive()
if len(sys.argv)>2:
    ui.layered_composite_worker=worker
    dialog=ui.LayeredCompositeDialog(parent);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    before=dialog.document();dialog.start('review',sys.argv[2]);wait();assert dialog.loaded is not None,dialog.status.text()
    assert dialog.document()==before;dialog.ply.setCurrentIndex(3);assert dialog.table.rowCount()>0
    assert dialog.case is dialog.loaded['case']
    dialog.field.setCurrentText('Displacement [m]');dialog.scale.setValue(100);dialog.selected_only.setChecked(True)
    dialog.show();app.processEvents();dialog.plotter.render()
    dialog.grab().save(str(Path(sys.argv[1])/'layered-composite-native-ui.png'))
    dialog.close()
assert parent.case is sentinel
parent.close();app.processEvents();(Path(sys.argv[1])/'layered-composite-ui-passed.txt').write_text('passed')
