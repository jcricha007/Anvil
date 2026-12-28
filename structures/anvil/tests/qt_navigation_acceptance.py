import sys
import time
from pathlib import Path
from PySide6 import QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
from anvil.solids import SolidCase
from anvil.workbench_navigation_ui import WorkflowBrowser
import anvil.whisper_exchange_ui as exchange


def run(output):
    app = Q.QApplication([])
    calls = []
    original = SolidWorkbench.open_transient_thermal_ui
    SolidWorkbench.open_transient_thermal_ui = lambda self: calls.append('thermal')
    w = SolidWorkbench()
    try:
        w.show()
        app.processEvents()
        assert [a.text() for a in w.menuBar().actions()] == ['File', 'Analysis', 'Studies', 'Results', 'Exchange']
        assert w.workflow_title.text() == 'Geometry and mesh'
        d = WorkflowBrowser(w)
        d.search.setText('transient thermal histories')
        assert d.list.currentItem().text(0) == 'Transient thermal histories'
        d.open_button.click()
        assert calls == ['thermal']
        d = WorkflowBrowser(w)
        d.search.setText('not-an-existing-workflow')
        assert not d.open_button.isEnabled()
        d.activate()
        assert calls == ['thermal']
        d.close()
        case = SolidCase.model_validate_json((Path(__file__).parent/'fixtures/solid_native/request.json').read_bytes())
        w.set_mesh(case.mesh)
        w.fixed(case)
        w.refresh_workflow()
        assert w.workflow_title.text() == 'Inputs assigned'
        w.focus_action.setChecked(True)
        assert w.model_panel.isHidden()
        w.open_next_step()
        assert not w.model_panel.isHidden()
        assert 'Analysis and mode shapes' in w.toolbox.itemText(w.toolbox.currentIndex())
        w.geometry_changed()
        w.refresh_workflow()
        assert w.workflow_title.text() == 'Geometry and mesh'
        w.busy = True
        w.refresh_workflow()
        assert not w.next_button.isEnabled()
        assert not w.workflow_button.isEnabled()
        w.open_workflow_browser()  # Must return immediately while busy.
        w.busy = False
        w.refresh_workflow()

        def accepted_review(directory, **kwargs):
            return dict(receipt_sha256='a'*64, source_sha256='b'*64, execution='completed',
                        integrity='passed', numerical='failed', physical='not_assessed',
                        receipt_binding='self_consistency_only', coefficients={}, warnings=[])
        exchange.inspect_whisper_export = accepted_review
        d = exchange.WhisperExchangeDialog(w)
        d.directory = str(output)
        d.begin()
        until = time.monotonic() + 5
        while d.busy and time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        assert not d.busy and 'Numerical: failed' in d.status.text()
        assert d.table.item(7, 1).text() == 'Unavailable'
        assert d.receipt_sha256 == 'a'*64

        def changed_review(directory, **kwargs):
            assert kwargs['expected_receipt_sha256'] == 'a'*64
            raise ValueError('Source changed')
        exchange.inspect_whisper_export = changed_review
        d.begin()
        assert d.table.rowCount() == 0
        until = time.monotonic() + 5
        while d.busy and time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        assert not d.busy and 'Source changed' in d.status.text()
        assert d.table.rowCount() == 0
        d.close()

        def slow_review(directory, **kwargs):
            while True:
                kwargs['checkpoint']()
                time.sleep(.01)
        exchange.inspect_whisper_export = slow_review
        d = exchange.WhisperExchangeDialog(w)
        d.directory = str(output)
        d.begin()
        d.cancel_button.click()
        until = time.monotonic() + 5
        while d.busy and time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        assert not d.busy and 'cancelled' in d.status.text()
        assert d.table.rowCount() == 0
        d.begin()
        d.reject()
        until = time.monotonic() + 5
        while d.busy and time.monotonic() < until:
            app.processEvents()
            time.sleep(.01)
        assert not d.busy and not d.timer.isActive()
        assert w.case == case
        (output/'navigation-passed.txt').write_text('passed')
    finally:
        w.busy = False
        w.close()
        SolidWorkbench.open_transient_thermal_ui = original


if __name__ == '__main__':
    run(Path(sys.argv[1]))
