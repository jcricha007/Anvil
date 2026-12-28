"""Regression for retrying a rejected editor case change."""

from pathlib import Path

import pytest


def test_case_switch_clears_previous_error_after_corrected_edit(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = pytest.importorskip("PySide6.QtWidgets")
    from anvil.structural_project_ui import StructuralProjectEditor
    from anvil.structural_projects import StructuralProject

    app = qt.QApplication.instance() or qt.QApplication([])
    fixture = Path(__file__).parents[1] / "examples/structural-project.json"
    data = StructuralProject.model_validate_json(fixture.read_bytes())
    editor = StructuralProjectEditor(data)
    try:
        editor.factors.setText("not-a-number")
        editor.case_combo.setCurrentIndex(1)
        assert editor.index == editor.case_combo.currentIndex() == 0
        assert editor.factors.text() == "not-a-number"
        assert "not-a-number" in editor.message.text()

        editor.factors.setText("0.25, 0.5")
        editor.case_combo.setCurrentIndex(1)
        assert editor.index == editor.case_combo.currentIndex() == 1
        assert editor.case_name.text() == data.cases[1].name
        assert editor.message.text() == ""

        editor.case_combo.setCurrentIndex(0)
        assert editor.factors.text() == "0.25, 0.5"
    finally:
        editor.close()
        app.processEvents()
