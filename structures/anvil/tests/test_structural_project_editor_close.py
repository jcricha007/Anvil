from pathlib import Path
from types import SimpleNamespace

import pytest

Q = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore
from PySide6.QtTest import QTest

from anvil import structural_projects
from anvil.structural_project_ui import StructuralProjectEditor


@pytest.fixture
def editor(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = Q.QApplication.instance() or Q.QApplication([])
    path = Path(__file__).resolve().parents[1] / "examples" / "structural-project.json"
    project = structural_projects.StructuralProject.model_validate_json(
        path.read_text(encoding="utf-8")
    )
    dialog = StructuralProjectEditor(project)
    dialog.show()
    app.processEvents()
    yield dialog
    dialog.hide()
    dialog.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def button(editor, label):
    return next(b for b in editor.findChildren(Q.QPushButton) if b.text() == label)


def click(editor, label):
    QTest.mouseClick(button(editor, label), QtCore.Qt.MouseButton.LeftButton)


def prompt(monkeypatch, *choices):
    questions = []
    answers = iter(choices)

    def question(parent, title, text, offered, default):
        questions.append((parent, title))
        buttons = Q.QMessageBox.StandardButton
        assert offered == buttons.Save | buttons.Discard | buttons.Cancel
        assert default == buttons.Cancel
        return next(answers)

    monkeypatch.setattr(Q.QMessageBox, "question", question)
    return questions


@pytest.mark.parametrize("route", ["Close", "Escape", "window close"])
def test_cancel_keeps_edits_and_discard_closes(editor, monkeypatch, route):
    buttons = Q.QMessageBox.StandardButton
    questions = prompt(monkeypatch, buttons.Cancel, buttons.Discard)
    editor.name.setFocus()
    editor.name.selectAll()
    QTest.keyClicks(editor.name, "Edited test project")

    def close():
        if route == "Close":
            click(editor, "Close")
        elif route == "Escape":
            QTest.keyClick(editor.name, QtCore.Qt.Key.Key_Escape)
        else:
            editor.close()

    close()
    assert editor.isVisible()
    assert editor.name.text() == "Edited test project"
    close()
    assert not editor.isVisible()
    assert len(questions) == 2


def test_clean_navigation_and_reverted_value_do_not_prompt(editor, monkeypatch):
    questions = prompt(monkeypatch)
    original = editor.name.text()
    editor.name.setText("Other name")
    editor.name.setText(original)
    editor.case_combo.setCurrentIndex(1)
    editor.case_combo.setCurrentIndex(0)
    editor.close()
    assert not editor.isVisible()
    assert questions == []


def test_close_saves_an_inactive_case_edit_before_closing(editor, monkeypatch, tmp_path):
    questions = prompt(monkeypatch, Q.QMessageBox.StandardButton.Save)
    path = tmp_path / "saved project.json"
    monkeypatch.setattr(Q.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    editor.case_name.setText("EditedCase")
    editor.case_combo.setCurrentIndex(1)
    click(editor, "Close")
    assert not editor.isVisible()
    assert len(questions) == 1
    saved = structural_projects.StructuralProject.model_validate_json(
        path.read_text(encoding="utf-8")
    )
    assert saved.cases[0].name == "EditedCase"


@pytest.mark.parametrize("reason", ["picker cancelled", "file exists", "invalid value"])
def test_unsuccessful_save_never_dismisses_editor(editor, monkeypatch, tmp_path, reason):
    questions = prompt(monkeypatch, Q.QMessageBox.StandardButton.Save)
    path = tmp_path / "existing.json"
    payload = b"must not change"
    path.write_bytes(payload)
    chosen = "" if reason == "picker cancelled" else str(path)
    monkeypatch.setattr(Q.QFileDialog, "getSaveFileName", lambda *args: (chosen, ""))
    value = "not a number" if reason == "invalid value" else "0.75, 1"
    editor.factors.setText(value)
    editor.close()
    assert len(questions) == 1
    assert editor.isVisible()
    assert editor.factors.text() == value
    assert path.read_bytes() == payload
    if reason != "picker cancelled":
        assert editor.message.text()


def test_explicit_save_resets_baseline(editor, monkeypatch, tmp_path):
    questions = prompt(monkeypatch)
    path = tmp_path / "saved.json"
    monkeypatch.setattr(Q.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    editor.name.setText("Changed project")
    click(editor, "Save project…")
    assert path.is_file()
    click(editor, "Close")
    assert not editor.isVisible()
    assert questions == []


def test_solve_acceptance_still_hands_off_draft_without_save(editor, monkeypatch):
    questions = prompt(monkeypatch)
    monkeypatch.setattr(
        structural_projects, "compile_case",
        lambda *args: SimpleNamespace(require_excitation=lambda: None),
    )
    editor.name.setText("Handoff test project")
    click(editor, "Solve all cases")
    assert editor.result() == Q.QDialog.DialogCode.Accepted
    assert editor.result_project.name == "Handoff test project"
    assert questions == []


def test_window_close_does_not_drop_an_active_table_edit(editor, monkeypatch):
    questions = prompt(monkeypatch, Q.QMessageBox.StandardButton.Cancel)
    editor.tabs.setCurrentIndex(1)
    item = editor.materials.item(0, 1)
    editor.materials.setCurrentItem(item)
    editor.materials.editItem(item)
    widget = editor.focusWidget()
    assert isinstance(widget, Q.QLineEdit)
    widget.selectAll()
    QTest.keyClicks(widget, "Edited material")
    editor.close()
    assert len(questions) == 1
    assert editor.isVisible()
    assert item.text() == "Edited material"
