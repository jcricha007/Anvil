"""Real Qt lifecycle and pressure rendering; controlled worker completions."""
from pathlib import Path
import sys,time
if sys.platform == 'win32':
    try: import gmsh  # Load CAD DLLs before VTK when available.
    except ImportError: pass
from PySide6 import QtWidgets as Q, QtCore
from anvil.solid_qt_ui import SolidWorkbench
import anvil.pressure_workflow_ui as ui
from anvil.curved_transfer import map_curved_pressure
from test_curved_transfer import curved_case

if sys.platform == 'win32':
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = Q.QApplication([]); workbench = SolidWorkbench()
assert workbench._pending_preset and not workbench.plotter.actors.get('vulcan-preview')
packet, case = curved_case(); packet['marker'] = 'skin'
workbench.set_mesh(case.mesh); workbench.case = case
assert workbench._pending_preset is None and workbench._pending_mesh
workbench.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
workbench.show()
app.processEvents()
assert not workbench._pending_mesh and 'vulcan-preview' not in workbench.plotter.actors
original = case.model_dump(mode='json')
dialog = ui.PressureStudyDialog(workbench)
assert not dialog.initial_convergence.isChecked()
dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.fields['source'].setText(str(Path(sys.argv[1])))
dialog.region.setCurrentText('skin')

def worker(messages, action, arguments):
    if action == 'preview':
        mapped, audit = map_curved_pressure(packet, arguments['case'], arguments['region'], arguments['mapping_options'])
        messages.put((action, dict(packet=packet, case=arguments['case'], mapped=mapped,
                                  audit=audit, bundle='controlled test snapshot'), None))
    else: raise AssertionError(action)
ui.workflow_worker = worker

def wait(predicate):
    deadline = time.monotonic()+15
    while not predicate():
        app.processEvents(); time.sleep(.01)
        assert time.monotonic() < deadline

dialog.begin_preview(); wait(lambda: not dialog.busy)
assert dialog.preview and dialog.solve_button.isEnabled(), dialog.status.text()
assert 'Applied force [N]' in dialog.details.toPlainText()
assert dialog.plotter is None
dialog.show(); app.processEvents(); dialog.plotter.render()
assert dialog.plotter.mesh is not None and 'Gauge pressure Pa' in dialog.plotter.mesh.point_data
if '--no-screenshots' not in sys.argv:
    dialog.grab().save(str(Path(sys.argv[1])/'pressure-ui.png'))
    dialog.plotter.screenshot(str(Path(sys.argv[1])/'pressure-surface.png'))
assert workbench.case.model_dump(mode='json') == original
dialog.mapping.setCurrentIndex(1)
assert dialog.preview is None and not dialog.solve_button.isEnabled()
assert not dialog.fields['distance'].isEnabled()
assert dialog.arguments()[2] == {'method': 'shared-quadratic'}
dialog.mapping.setCurrentIndex(0)
assert dialog.fields['distance'].isEnabled()
dialog.mapping.setCurrentIndex(dialog.mapping.findData('planar-quadratic'))
assert dialog.arguments()[2] is None
assert not dialog.fields['distance'].isEnabled()
dialog.mapping.setCurrentIndex(0)
dialog.fields['E'].setText('60000000000')
assert dialog.preview is None and not dialog.solve_button.isEnabled()
dialog.begin_preview(); wait(lambda: not dialog.busy)
assert dialog.preview
workbench.geometry_dirty = True
dialog.begin_solve()
assert not dialog.busy and 'changed' in dialog.status.text()
workbench.geometry_dirty = False

def delayed(messages, action, arguments):
    arguments['cancel_event'].wait(10)
    messages.put((action, None, InterruptedError('canceled')))
ui.workflow_worker = delayed
dialog.begin_preview(); assert dialog.busy
dialog.reject(); wait(lambda: not dialog.busy)
assert dialog.preview is None and not dialog.timer.isActive() and dialog.plotter is None
# An unrelated archive must not bind its mesh to the current HELIX revision.
opened = ui.PressureStudyDialog(workbench)
workbench._skyfall_linked_mesh = workbench.mesh
workbench.load_review = lambda review: workbench.set_mesh(case.mesh.model_copy(deep=True))
opened.review = {'fixture': 'opened archive'}
opened.load_result()
assert workbench._skyfall_linked_mesh is None

# SKYFALL offers the current result, but a preview keeps the selected run identity.
from copy import deepcopy
from types import SimpleNamespace
source = dict(id='whisper-1', revision='design-1', domains={'geometry': 'same'},
              evidence=str(Path(sys.argv[1])/'cfd-run'))
workbench._skyfall_design_bridge = SimpleNamespace(pressure_source=lambda: deepcopy(source))
linked = ui.PressureStudyDialog(workbench)
linked.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
assert linked.text('source') == source['evidence']
assert 'whisper-1' in linked.source_note.text()
linked.region.setCurrentText('skin')
ui.workflow_worker = worker
linked.begin_preview(); wait(lambda: not linked.busy)
assert linked.preview and linked.preview_source['id'] == 'whisper-1'
source['id'] = 'whisper-2'
assert linked.preview_source['id'] == 'whisper-1'

events = []
workbench._skyfall_analysis_event = lambda event, **values: events.append((event, values))
def completed_worker(messages, action, arguments):
    assert action == 'solve'
    messages.put((action, {'coupling_directory': str(Path(sys.argv[1])/'retained-fea')}, None))
ui.workflow_worker = completed_worker
linked.begin_solve()
assert events[-1][0] == 'started' and events[-1][1]['upstream']['id'] == 'whisper-1'
assert events[-1][1]['inputs']['pressure_sha256'] == linked.preview['audit']['pressure_sha256']
# A late model edit must also be reported as unsuccessful to SKYFALL.
workbench.geometry_dirty = True
wait(lambda: not linked.busy)
assert events[-1][0] == 'finished' and not events[-1][1]['success']
assert 'Model changed' in events[-1][1]['detail']
assert linked.review is None
workbench.geometry_dirty = False
linked.reject()

latest = ui.PressureStudyDialog(workbench)
latest.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
latest.preview = {'old': 'preview'}
source['id'] = 'whisper-3'  # Same folder, different captured job.
latest.use_current_source()
assert latest.preview is None and latest.pressure_source['id'] == 'whisper-3'
latest.fields['source'].setText(str(Path(sys.argv[1])/'independent'))
assert latest.captured_source() is None
# A completed study cannot overwrite model edits made before clicking View result.
latest.review = {'saved': 'result'}; latest.result_from_current_study = True
loaded = []
workbench.load_review = lambda review: loaded.append(review)
workbench.geometry_dirty = True
latest.load_result()
assert not loaded and latest.review is None and 'Model changed' in latest.status.text()
workbench.geometry_dirty = False
latest.reject()
workbench.close(); app.processEvents()
(Path(sys.argv[1])/'pressure-ui-passed.txt').write_text('passed')
