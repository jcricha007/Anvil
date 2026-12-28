"""Only successful operations move the mesh editor's file-picker location."""
from types import SimpleNamespace
from unittest.mock import Mock

from anvil import mesh_ui


def test_mesh_picker_keeps_last_successful_directory_across_open_save_and_cancel(tmp_path, monkeypatch):
    first = tmp_path / "existing" / "project.json"
    second = tmp_path / "other" / "mesh.json"
    broken = tmp_path / "wrong" / "broken.json"
    errors = []
    def attempt(fn):
        try:
            fn()
        except ValueError as exc:
            errors.append(str(exc))
    panel = SimpleNamespace(_picker_directory="", _try=attempt, mesh=object(), project=Mock())
    panel._pick_source = lambda **options: mesh_ui.MeshPanel._pick_source(panel, **options)
    panel._remember_path = lambda path: mesh_ui.MeshPanel._remember_path(panel, path)
    def import_path(path):
        if path == str(broken):
            raise ValueError("broken")
    panel.import_path = import_path
    open_dialog = Mock(side_effect=[str(first), str(broken), ""])
    save_dialog = Mock(side_effect=[str(second), ""])
    write = Mock()
    monkeypatch.setattr(mesh_ui.filedialog, "askopenfilename", open_dialog)
    monkeypatch.setattr(mesh_ui.filedialog, "asksaveasfilename", save_dialog)
    monkeypatch.setattr(mesh_ui, "write_mesh", write)
    mesh_ui.MeshPanel.open_dialog(panel)
    mesh_ui.MeshPanel.import_dialog(panel)
    assert errors == ["broken"]
    mesh_ui.MeshPanel.save_mesh(panel)
    mesh_ui.MeshPanel.import_dialog(panel)
    mesh_ui.MeshPanel.save_project(panel)
    assert open_dialog.call_args_list[1].kwargs["initialdir"] == str(first.parent)
    assert save_dialog.call_args_list[0].kwargs["initialdir"] == str(first.parent)
    assert open_dialog.call_args_list[2].kwargs["initialdir"] == str(second.parent)
    assert save_dialog.call_args_list[1].kwargs["initialdir"] == str(second.parent)
    write.assert_called_once_with(panel.mesh, str(second), overwrite=True)
