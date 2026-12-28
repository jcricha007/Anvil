"""Qt envelope lifecycle and field rendering using controlled replay data."""
import sys
import time
from pathlib import Path

if sys.platform == 'win32':
    try: import gmsh
    except ImportError: pass
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
import anvil.pressure_envelope_ui as ui
from test_cfd_transfer import interface

app = Q.QApplication([])
window = SolidWorkbench(hosted=True)
_, case = interface()
window.set_mesh(case.mesh); window.case = case
original = window.active_case().model_dump(mode='json')
dialog = ui.PressureEnvelopeDialog(window)
dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
dialog.add_source('A', Path(sys.argv[1])/'a')
dialog.add_source('B', Path(sys.argv[1])/'b')
fields = dict(displacement_m=np.ones(10), nodal_von_mises_pa=np.arange(10.),
              element_peak_von_mises_pa=np.array([12.]))
comparison = dict(mesh=case.mesh, fields=fields, governing={key: np.ones(len(values), dtype=int) for key, values in fields.items()},
    cases=[dict(index=i, label=label, source_run_id=f'run-{i}', reference_pressure_pa=100000,
                support_count=4, directory=label, maxima={key: float(values.max()) for key, values in fields.items()})
           for i, label in enumerate(['A', 'B'], 1)], scope='Controlled UI test data',
    sources=dialog.sources(), pins=['a'*64, 'b'*64])
def worker(action, sources, pins, output, messages, cancel): messages.put((action, comparison, None))
ui.envelope_worker = worker
def wait():
    deadline = time.monotonic()+20
    while dialog.busy:
        app.processEvents(); time.sleep(.01)
        assert time.monotonic() < deadline
dialog.begin_compare(); wait()
assert dialog.comparison and dialog.export_button.isEnabled()
for name in ui.FIELDS:
    dialog.field.setCurrentText(name); app.processEvents()
assert 'run-1' in dialog.details.toPlainText()
assert window.active_case().model_dump(mode='json') == original
dialog.table.item(0, 0).setText('Renamed')
assert dialog.comparison is None and not dialog.export_button.isEnabled()

# Late successful completion after cancellation must not publish an envelope.
def delayed(action, sources, pins, output, messages, cancel):
    cancel.wait(10)
    messages.put((action, comparison, None))
ui.envelope_worker = delayed
dialog.begin_compare(); dialog.cancel_task(); wait()
assert dialog.comparison is None and not dialog.export_button.isEnabled()
dialog.begin_compare(); dialog.reject()
assert dialog.busy
wait()
assert not dialog.timer.isActive()
assert window.active_case().model_dump(mode='json') == original
window.close(); app.processEvents()
(Path(sys.argv[1])/'envelope-ui-passed.txt').write_text('passed')
