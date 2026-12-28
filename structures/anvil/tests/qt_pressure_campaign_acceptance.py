"""Campaign authoring, draft replay and cancel/stale-model Qt acceptance."""
import sys
import time
from pathlib import Path
if sys.platform == 'win32':
    try: import gmsh
    except ImportError: pass
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
from anvil.cfd_transfer import _digest
import anvil.pressure_campaign_ui as campaign_ui
import anvil.pressure_campaign_run_ui as run_ui
from test_cfd_transfer import interface

qt = Q.QApplication([]); parent = SolidWorkbench(hosted=True)
_, case = interface(); parent.set_mesh(case.mesh); parent.case = case
original = parent.active_case().model_dump(mode='json')
parent._anvil_tool_documents = {'pressure_campaign': dict(name='', cases=[dict(label='', directory='')])}
dialog = campaign_ui.PressureCampaignDialog(parent)
dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
assert dialog.campaign_name.text() == '' and dialog.table.rowCount() == 1
assert dialog.comparison is None and not dialog.export_button.isEnabled()
dialog.table.selectRow(0); dialog.remove_runs()
dialog.campaign_name.setText('Campaign')
dialog.add_source('A', str(Path(sys.argv[1])/'a')); dialog.add_source('B', str(Path(sys.argv[1])/'b'))
fields = dict(displacement_m=np.ones(10), nodal_von_mises_pa=np.arange(10.), element_peak_von_mises_pa=np.array([12.]))
comparison = dict(mesh=case.mesh, fields=fields, governing={key: np.ones(len(value), dtype=int) for key,value in fields.items()},
    sources=dialog.sources(), pins=['a'*64, 'b'*64], scope='Controlled UI replay',
    campaign_sources=[dict(**s, evidence_sha256='a'*64) for s in dialog.sources()],
    cases=[dict(index=i, label=str(i), source_run_id=f'run-{i}', reference_pressure_pa=100000,
                support_count=4, directory=str(i), maxima={key:float(v.max()) for key,v in fields.items()}) for i in (1,2)])
def worker(action, sources, pins, output, name, messages, cancel): messages.put((action,comparison,None))
campaign_ui.campaign_worker = worker
def wait(widget):
    deadline = time.monotonic()+20
    while widget.busy:
        qt.processEvents(); time.sleep(.01)
        assert time.monotonic() < deadline
dialog.begin_compare(); wait(dialog)
assert dialog.comparison and parent._anvil_tool_documents['pressure_campaign']['cases'][0]['evidence_sha256'] == 'a'*64
dialog.table.item(0,0).setText('Renamed')
assert dialog.comparison is None and parent._anvil_tool_documents['pressure_campaign']['cases'][0]['label'] == 'Renamed'
dialog.close()
assert parent.active_case().model_dump(mode='json') == original

run = run_ui.PressureCampaignRunDialog(parent); run.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
run.region.setCurrentText('wall'); run.mapping.setCurrentIndex(run.mapping.findData('planar-quadratic'))
for index in (1,2): run.add_condition(dict(label=f'Load {index}', source=str(Path(sys.argv[1])/str(index)), marker='wall', reference_pressure_pa='100000'))
def prepare(action, arguments, messages):
    assert action == 'preview'
    request = arguments['request']
    messages.put((action, dict(directory=Path(sys.argv[1]), request_sha256=_digest(request.model_dump(mode='json')),
        preview_sha256='a'*64, conditions=[dict(label=c.label, pressure_sha256='b'*64,transfer={'target_force_n':[0,0,1]}) for c in request.conditions]),None))
run_ui.run_worker = prepare
run.begin_preview(); wait(run)
assert run.preview and run.run_button.isEnabled()
parent.inputs['E'].setText('140000000000')
run.begin_run()
assert not run.busy and run.preview is None and 'changed after review' in run.status.text()
run.fields['name'].setText('')
assert parent._anvil_tool_documents['pressure_campaign_run']['name'] == ''
run.fields['name'].setText('Restored name')
def late(action, arguments, messages):
    arguments['cancel_event'].wait(10)
    messages.put((action,dict(directory=Path(sys.argv[1])),None))
run_ui.run_worker = late
run.begin_preview(); assert run.busy
run.reject(); wait(run)
assert run.preview is None and not run.timer.isActive()
parent.close(); qt.processEvents()
(Path(sys.argv[1])/'campaign-ui-passed.txt').write_text('passed')
