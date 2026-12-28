from types import SimpleNamespace

import pytest

from anvil import structural_project_ui as ui


@pytest.mark.parametrize("payload", ["[]", "null", "42", '"hello"'])
def test_project_picker_explains_why_non_object_json_is_refused(tmp_path, monkeypatch, payload):
    document = tmp_path / "selection.json"
    document.write_text(payload, encoding="utf-8")
    seen = []
    window = SimpleNamespace(error=seen.append, show_structural_editor=lambda *_: pytest.fail("unexpected editor"))
    monkeypatch.setattr(ui.Q.QFileDialog, "getOpenFileName", lambda *args: (str(document), "JSON"))
    ui.StructuralProjectWorkbenchMixin.edit_structural_project_ui(window)
    assert len(seen) == 1
    assert isinstance(seen[0], ui.CaseError)
    assert "expected a project or request json object" in str(seen[0]).lower()
