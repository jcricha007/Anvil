"""Real modal workflow, worker replay, draft persistence and cancellation."""
import json
import os
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
Q = pytest.importorskip('PySide6.QtWidgets')
from PySide6 import QtCore

from anvil.composite_laminate_archives import save_laminate_run
from anvil.composite_laminates import example_laminate
from anvil.strength_ui import StrengthAssessmentDialog
from anvil.strength_models import StrengthRequest


def drain(app, dialog):
    deadline = time.monotonic()+30
    while dialog.busy and time.monotonic() < deadline:
        app.processEvents(); time.sleep(.005)
    app.processEvents()
    assert not dialog.busy, dialog.status.text()


def test_modal_cards_review_portable_reopen_csv_and_no_main_job(tmp_path):
    app = Q.QApplication.instance() or Q.QApplication([])
    parent = Q.QWidget(); parent.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    parent._anvil_tool_documents = {}; parent.active_job = object(); previous_job = parent.active_job
    dialog = StrengthAssessmentDialog(parent); dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    source = save_laminate_run(example_laminate(), tmp_path/'section')
    dialog.source_kind.setCurrentText('laminate_section'); dialog.source_directory.setText(str(source))
    dialog.start('template'); drain(app, dialog)
    data = json.loads(dialog.editor.toPlainText())
    assert all(v is None for card in data['cards'].values() for v in card['values_pa'].values())
    dialog.start('review'); drain(app, dialog)
    assert dialog.result is None and not dialog.export_button.isEnabled()
    environment = dict(temperature_k=293.15, condition='Synthetic GUI test only')
    data['environment'] = environment
    for card in data['cards'].values():
        card.update(environment=environment, source='GUI fixture, not design allowables', revision='test1',
            qualification_basis='Unqualified fixture; no aircraft use')
        card['values_pa'] = {name: 100e6 for name in card['values_pa']}
    StrengthRequest.model_validate(data)
    dialog.editor.setPlainText(json.dumps(data))
    dialog.start('review'); drain(app, dialog)
    assert dialog.result is not None, dialog.status.text()
    assert 'Governing location' in dialog.results.toPlainText()
    dialog.start('save', str(tmp_path/'assessments')); drain(app, dialog)
    assert dialog.archive is not None, dialog.status.text()
    archive = dialog.archive
    dialog.start('csv', str(tmp_path/'strength.csv')); drain(app, dialog)
    assert (tmp_path/'strength.csv').is_file()
    assert parent.active_job is previous_job
    dialog.editor.setPlainText('{ incomplete retained draft')
    assert dialog.result is None and dialog.archive is None
    assert parent._anvil_tool_documents['strength']['request_text'] == '{ incomplete retained draft'
    dialog.start('open', str(archive)); drain(app, dialog)
    assert dialog.result is not None and dialog.export_button.isEnabled()
    assert dialog.source_directory.text() == str(archive/'source')
    # External corruption cannot leave a previous green review visible when a
    # fresh source replay fails, even when the authored request did not change.
    (archive/'source/result.json').write_text('{}', encoding='utf-8')
    dialog.start('review'); drain(app, dialog)
    assert dialog.result is None and dialog.archive is None and not dialog.results.toPlainText()
    dialog.reject(); parent.close()


def test_worker_cancellation_and_stale_programmatic_edit(tmp_path):
    app = Q.QApplication.instance() or Q.QApplication([])
    parent = Q.QWidget(); parent.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    dialog = StrengthAssessmentDialog(parent)
    source = save_laminate_run(example_laminate(), tmp_path)
    dialog.source_kind.setCurrentText('laminate_section'); dialog.source_directory.setText(str(source))
    dialog.start('template'); dialog.cancel_task(); drain(app, dialog)
    assert dialog.result is None and dialog.editor.toPlainText() == ''
    dialog.start('template'); dialog.editor.setPlainText('new incomplete draft'); drain(app, dialog)
    assert dialog.editor.toPlainText() == 'new incomplete draft'
    assert 'changed' in dialog.status.text()
    dialog.reject(); parent.close()
