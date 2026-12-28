"""Keyboard regressions for the workflow browser, using inert actions."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from anvil.workbench_navigation_ui import WorkflowBrowser


@pytest.fixture
def browser():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    parent = QtWidgets.QWidget()
    parent.busy = False
    triggered = []
    actions = []
    for label in ("Read report", "Filter report", "Export preview", "Copy report"):
        action = QtGui.QAction(label, parent)
        action.triggered.connect(lambda _checked=False, text=label: triggered.append(text))
        actions.append(action)
    actions[1].setEnabled(False)
    parent.workflow_actions = [("Review", action) for action in actions]
    dialog = WorkflowBrowser(parent)
    dialog.show()
    app.processEvents()
    yield dialog, triggered
    dialog.close()
    parent.close()
    app.processEvents()


def test_search_arrows_skip_disabled_and_hidden_results_and_enter_activates(browser):
    dialog, triggered = browser
    dialog.search.setText("report")
    assert dialog.list.currentItem().text(0) == "Read report"
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Down)
    assert dialog.list.currentItem().text(0) == "Copy report"
    assert dialog.search.hasFocus()
    assert dialog.search.text() == "report"
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Return)
    assert triggered == ["Copy report"]


def test_search_arrows_stay_at_bounds_and_ignore_modified_key(browser):
    dialog, triggered = browser
    dialog.search.setText("report")
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Up)
    assert dialog.list.currentItem().text(0) == "Read report"
    QtTest.QTest.keyClick(
        dialog.search, QtCore.Qt.Key.Key_Down, QtCore.Qt.KeyboardModifier.ControlModifier,
    )
    assert dialog.list.currentItem().text(0) == "Read report"
    for _ in range(2):
        QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Down)
    assert dialog.list.currentItem().text(0) == "Copy report"
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Up)
    assert dialog.list.currentItem().text(0) == "Read report"
    dialog.search.setText("no such workflow")
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Down)
    QtTest.QTest.keyClick(dialog.search, QtCore.Qt.Key.Key_Return)
    assert dialog.list.currentItem() is None
    assert not dialog.open_button.isEnabled()
    assert not triggered
