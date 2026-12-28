import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import time
import threading
import pytest

pytest.importorskip('PySide6')
from PySide6 import QtWidgets as Q
from anvil.harmonic_archives import create_harmonic_run, read_harmonic_run
from anvil.harmonic_review_ui import HarmonicReviewDialog, compare_archive
from test_harmonic import native_request, FIXTURE


@pytest.fixture(scope='module')
def app():
    return Q.QApplication.instance() or Q.QApplication([])


@pytest.fixture
def archive(tmp_path):
    return create_harmonic_run(native_request(), FIXTURE, tmp_path/'harmonic')


def finish(dialog, app):
    end = time.monotonic()+60
    while dialog.busy and time.monotonic() < end:
        app.processEvents()
        dialog.poll()
        time.sleep(.01)
    assert not dialog.busy


def test_replay_inspect_compare_export_and_reopen(app, archive, tmp_path):
    dialog = HarmonicReviewDialog()
    dialog.show()
    assert not dialog.export_button.isEnabled()
    dialog.load_archive(archive)
    finish(dialog, app)
    assert dialog.loaded is not None
    assert dialog.frequency.count() == 2
    assert dialog.table.rowCount() == 2
    dialog.frequency.setCurrentIndex(1)
    dialog.node.setValue(1)
    dialog.quantity.setCurrentIndex(2)
    assert 'm/s^2' in dialog.sample.text()
    dialog.compare()
    finish(dialog, app)
    result = json.loads(dialog.evidence.toPlainText())
    assert not result['native_harmonic_executed']
    assert len(result['edges']) == 4
    dialog.counts.setText('1,1,3')
    assert not dialog.evidence.toPlainText()
    dialog.compare()
    assert not dialog.busy
    assert 'increasing' in dialog.status.text()
    output = tmp_path/'cycle.pvd'
    dialog.export_cycle(output)
    finish(dialog, app)
    assert output.exists()
    assert 'ParaView GUI validation has not been performed' in dialog.status.text()
    before = output.read_bytes()
    dialog.export_cycle(output)
    finish(dialog, app)
    assert dialog.loaded is None
    assert not dialog.export_button.isEnabled()
    assert before == output.read_bytes()
    dialog.node.setMaximum(100000)
    dialog.node.setValue(100000)
    dialog.load_archive(archive)
    assert dialog.node.value() == 0
    finish(dialog, app)
    assert dialog.loaded is not None
    dialog.reject()
    assert not dialog.isVisible()


def test_failed_load_clears_and_cancel_preserves(app, archive, monkeypatch, tmp_path):
    dialog = HarmonicReviewDialog()
    dialog.load_archive(archive)
    finish(dialog, app)
    saved = dialog.loaded
    monkeypatch.setattr(Q.QFileDialog, 'getExistingDirectory', lambda *a: '')
    dialog.choose_archive()
    assert dialog.loaded is saved
    monkeypatch.setattr(Q.QFileDialog, 'getSaveFileName', lambda *a: ('', ''))
    dialog.choose_export()
    assert dialog.loaded is saved and not dialog.busy
    dialog.load_archive(tmp_path/'missing')
    finish(dialog, app)
    assert dialog.loaded is None and dialog.table.rowCount() == 0
    assert not dialog.sample.text()
    dialog.close()


def test_busy_repeated_and_interrupted_flow(app, archive):
    dialog = HarmonicReviewDialog()
    dialog.show()
    gate = threading.Event()
    dialog.start('load', lambda: (gate.wait(10), read_harmonic_run(archive))[1])
    try:
        dialog.load_archive('missing')
        dialog.compare()
        dialog.export_cycle('ignored.pvd')
        dialog.reject()
        dialog.close()
        assert dialog.isVisible() and dialog.busy
        assert not dialog.close_button.isEnabled()
    finally:
        gate.set()
    finish(dialog, app)
    assert dialog.loaded is not None
    dialog.close()
    assert not dialog.isVisible()


def test_tamper_after_review_refuses_export(app, archive, tmp_path):
    dialog = HarmonicReviewDialog()
    dialog.load_archive(archive)
    finish(dialog, app)
    path = archive/'request.json'
    data = json.loads(path.read_text())
    data['load_factor'] = 2
    path.write_text(json.dumps(data))
    output = tmp_path/'stale.pvd'
    dialog.export_cycle(output)
    finish(dialog, app)
    assert not output.exists()
    assert dialog.loaded is None
    assert 'refused' in dialog.status.text()
    dialog.close()


def test_compare_rejects_source_changes_during_calculation(archive, monkeypatch):
    import anvil.harmonic_review_ui as ui
    snapshot = read_harmonic_run(archive)['report']
    real = ui.study_harmonic_sensitivity
    def mutate(*args):
        result = real(*args)
        path = archive/'request.json'
        data = json.loads(path.read_text())
        data['load_factor'] = 2
        path.write_text(json.dumps(data))
        return result
    monkeypatch.setattr(ui, 'study_harmonic_sensitivity', mutate)
    with pytest.raises(ValueError, match='identity'):
        compare_archive(archive, snapshot, [1,2,3])


def test_menu_reachable():
    from pathlib import Path
    source = (Path(__file__).parents[1]/'src/anvil/solid_qt_ui.py').read_text()
    assert '("Harmonic archive review", self.open_harmonic_review_ui)' in source
