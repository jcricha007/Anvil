"""The picker mirrors host actions instead of offering unavailable commands."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
Q = pytest.importorskip('PySide6.QtWidgets')
from PySide6 import QtGui
from anvil.workbench_navigation_ui import WorkflowBrowser


@pytest.fixture
def browser():
    app = Q.QApplication.instance() or Q.QApplication([])
    parent = Q.QWidget()
    parent.busy = False
    actions = [QtGui.QAction(name, parent) for name in ('Open Alpha', 'Open Beta')]
    parent.workflow_actions = [('Workspace', a) for a in actions]
    dialog = WorkflowBrowser(parent)
    yield dialog, actions, parent
    dialog.close()
    parent.close()
    app.processEvents()


def test_initially_unavailable_action_cannot_be_selected(browser):
    dialog, actions, parent = browser
    actions[0].setEnabled(False)
    dialog.search.setText('Alpha')
    assert not dialog.open_button.isEnabled()
    assert dialog.list.topLevelItem(0).isDisabled()
    called = []
    actions[0].triggered.connect(lambda: called.append(True))
    dialog.activate()
    assert called == []


def test_selection_updates_open_button_and_disabled_action_can_recover(browser):
    dialog, actions, parent = browser
    dialog.search.setText('Alpha')
    actions[0].setEnabled(False)
    assert not dialog.open_button.isEnabled()
    actions[0].setEnabled(True)
    assert dialog.open_button.isEnabled()
    assert not dialog.list.topLevelItem(0).isDisabled()


def test_hidden_action_removed_from_search_and_becomes_available_again(browser):
    dialog, actions, parent = browser
    dialog.search.setText('Alpha')
    actions[0].setVisible(False)
    assert dialog.list.topLevelItem(0).isHidden()
    assert not dialog.open_button.isEnabled()
    actions[0].setVisible(True)
    assert not dialog.list.topLevelItem(0).isHidden()
    assert dialog.open_button.isEnabled()


def test_action_rename_refreshes_search_and_preserves_other_selection(browser):
    dialog, actions, parent = browser
    dialog.list.setCurrentItem(dialog.list.topLevelItem(1))
    actions[0].setText('Renamed Alpha')
    assert dialog.list.currentItem() is dialog.list.topLevelItem(1)
    assert dialog.list.topLevelItem(0).text(0) == 'Renamed Alpha'
    dialog.search.setText('Renamed')
    assert dialog.list.currentItem() is dialog.list.topLevelItem(0)


def test_no_match_recovery_and_enabled_activation(browser):
    dialog, actions, parent = browser
    called = []
    actions[1].triggered.connect(lambda: called.append(True))
    dialog.search.setText('missing')
    assert dialog.list.currentItem() is None
    assert not dialog.open_button.isEnabled()
    dialog.activate()
    assert called == []
    dialog.search.setText('Beta')
    parent.busy = True
    dialog.activate()
    assert called == []
    parent.busy = False
    dialog.open_button.click()
    assert called == [True]
    assert dialog.result() == Q.QDialog.Accepted
