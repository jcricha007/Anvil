"""Controlled Qt mesh lifecycle, stale edits, cancellation and explicit apply."""
import sys,time
from pathlib import Path
from types import SimpleNamespace
if sys.platform == 'win32':
    try: import gmsh
    except ImportError: pass
from PySide6 import QtWidgets as Q,QtCore
from anvil.solid_qt_ui import SolidWorkbench
from anvil import pressure_mesh_ui as ui
from test_pressure_mesh import packet_and_mesh
app=Q.QApplication([]); window=SolidWorkbench(hosted=True)
packet,mesh=packet_and_mesh();window.set_mesh(mesh)
initial=window.mesh.model_dump(mode='json')
dialog=ui.PressureMeshDialog(window);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.fields['source'].setText(str(Path(sys.argv[1])/'source'))
value=dict(mesh=mesh.model_copy(deep=True),directory=Path(sys.argv[1]),report={'checks':{'nodes':10,'elements':1}})
def worker(args,messages,cancel): messages.put((value,None))
ui.mesh_worker=worker
def wait():
    deadline=time.monotonic()+20
    while dialog.busy:
        app.processEvents();time.sleep(.01)
        assert time.monotonic()<deadline
dialog.begin();wait()
assert dialog.loaded and dialog.apply_button.isEnabled()
assert window.mesh.model_dump(mode='json')==initial
window.inputs['E'].setText('90000000000')
dialog.apply()
assert dialog.loaded is None and 'changed' in dialog.status.text()
dialog.close()

dialog=ui.PressureMeshDialog(window);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.fields['source'].setText(str(Path(sys.argv[1])/'source'))
def delayed(args,messages,cancel):
    cancel.wait(10);messages.put((value,None))
ui.mesh_worker=delayed
dialog.begin();dialog.cancel_task();wait()
assert dialog.loaded is None and window.mesh.model_dump(mode='json')==initial
dialog.begin();dialog.reject();wait()
assert not dialog.timer.isActive()

dialog=ui.PressureMeshDialog(window);dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.fields['source'].setText(str(Path(sys.argv[1])/'source'));ui.mesh_worker=worker
dialog.begin();wait()
def unavailable(): raise ValueError('source unavailable')
window._skyfall_design_bridge=SimpleNamespace(pressure_mesh_source=unavailable)
dialog.apply()
assert window.mesh is value['mesh'] and window._skyfall_linked_mesh is None
window.close();app.processEvents()
(Path(sys.argv[1])/'pressure-mesh-ui-passed.txt').write_text('passed')
