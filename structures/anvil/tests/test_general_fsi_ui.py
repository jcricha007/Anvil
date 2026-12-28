"""Draft persistence and close/cancel lifecycle; no native qualification claim."""
import time
import pytest
pytest.importorskip('PySide6')
from PySide6 import QtCore,QtWidgets as Q
from anvil.general_fsi_ui import GeneralFSIDialog


@pytest.fixture
def app():
    application=Q.QApplication.instance() or Q.QApplication([])
    yield application


def test_incomplete_draft_restores_without_a_prepared_or_native_result(app):
    host=Q.QWidget();first=GeneralFSIDialog(host)
    first.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    first.fields['region'].setText('unfinished region')
    first.fields['relaxation'].setText('incomplete')
    saved=first.document();first.reject()
    restored=GeneralFSIDialog(host);restored.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    assert restored.document()==saved and restored.prepared is None
    assert not restored.run_button.isEnabled()
    restored.prepared='old';restored.run_button.setEnabled(True)
    restored.fields['region'].setText('changed')
    assert restored.prepared is None and not restored.run_button.isEnabled()
    restored.reject();host.close()


def test_close_keeps_dialog_busy_until_worker_acknowledges_cancel(app,monkeypatch):
    def controlled(action,fields,directory,messages,cancel):
        cancel.wait(5)
        time.sleep(.05)
        messages.put((action,None,InterruptedError('owned task stopped')))
    monkeypatch.setattr('anvil.general_fsi_ui.general_fsi_worker',controlled)
    host=Q.QWidget();dialog=GeneralFSIDialog(host)
    dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    dialog.start('prepare');dialog.reject()
    assert dialog.busy and dialog._closing and dialog.cancel_event.is_set()
    deadline=time.monotonic()+5
    while dialog.busy and time.monotonic()<deadline:
        app.processEvents();time.sleep(.01)
    assert not dialog.busy and not dialog.timer.isActive()
    host.close()
