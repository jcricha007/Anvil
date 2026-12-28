from types import SimpleNamespace
from unittest.mock import Mock

from anvil import solid_qt_ui as ui


def test_invalid_open_model_preserves_current_analysis_selection(tmp_path, monkeypatch):
    path = tmp_path / "invalid.json"
    analysis = Mock()
    workbench = SimpleNamespace(inputs={"analysis": analysis}, error=Mock(), set_mesh=Mock())
    monkeypatch.setattr(ui, "Q", SimpleNamespace(
        QFileDialog=SimpleNamespace(getOpenFileName=lambda *args: (str(path), "")),
    ))
    for payload in ("[]", "{}"):
        path.write_text(payload, encoding="utf-8")
        ui.SolidWorkbench.open_model(workbench)
        analysis.setCurrentText.assert_not_called()
        workbench.set_mesh.assert_not_called()
    assert workbench.error.call_count == 2
    assert "solid model JSON object" in str(workbench.error.call_args_list[0].args[0])
