"""Exercise the optional project browser with actual temporary host projects."""

import hashlib
from pathlib import Path
import time

import pytest

from anvil import valinor, valinor_launch as launch
from anvil.valinor_models import decode


ROOT = Path(__file__).resolve().parents[1] / "structures/anvil"
EXAMPLES = ROOT / "examples"
PROJECT = EXAMPLES / "structural-project.json"
MODAL = EXAMPLES / "modal-solid.json"


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from anvil import valinor_ui as ui

    app = widgets.QApplication.instance() or widgets.QApplication([])
    yield app, ui
    app.processEvents()


def drain(app, dialog):
    end = time.monotonic() + 35
    while dialog.task is not None:
        assert time.monotonic() < end, "Project transfer timed out"
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def require_bridge():
    try:
        valinor.bridge_path()
    except FileNotFoundError:
        pytest.skip("Build the optional AnvilBridge to exercise real projects.")


def test_browser_create_add_revise_review_history_and_open(desktop, tmp_path, monkeypatch):
    require_bridge()
    app, ui = desktop
    from anvil.structural_project_ui import StructuralProjectEditor

    original = decode(PROJECT.read_bytes())[1]
    editor = StructuralProjectEditor(original)
    editor.name.setText("Revised structural model")
    dialog = ui.ProjectDialog(editor, current=editor.project)
    files = [tmp_path / name for name in ("one.valinor", "two.valinor", "three.valinor", "copy.json")]
    outputs = iter(files)
    opened = []
    monkeypatch.setattr(ui.Q.QFileDialog, "getSaveFileName", lambda *a: (str(next(outputs)), ""))
    monkeypatch.setattr(ui.Q.QFileDialog, "getOpenFileName", lambda *a: (str(MODAL), ""))
    monkeypatch.setattr(ui.Q.QMessageBox, "exec", lambda *a: ui.Q.QMessageBox.Yes)
    monkeypatch.setattr(ui, "launch_copy", lambda *args: opened.append(args))
    try:
        dialog.show()
        assert not dialog.add.isEnabled() and dialog.create.isEnabled()
        dialog.create.click()
        assert not dialog.close()
        drain(app, dialog)
        assert dialog.path == files[0], dialog.status.text()
        assert dialog.selected()["supported"]
        doc = dialog.selected()["id"]
        initial = files[0].read_bytes()
        dialog.review.click()
        drain(app, dialog)
        assert "4 cases" in dialog.status.text()
        dialog.choose_model()
        dialog.add.click()
        drain(app, dialog)
        assert dialog.path == files[1], dialog.status.text()
        assert dialog.documents.topLevelItemCount() == 2
        assert dialog.selected()["id"] != doc
        editor.name.setText("Latest edit")
        dialog.use_current.setChecked(True)
        dialog.documents.setCurrentItem(dialog.documents.topLevelItem(0))
        assert dialog.selected()["id"] == doc
        dialog.revise.click()
        drain(app, dialog)
        assert dialog.path == files[2], dialog.status.text()
        assert dialog.selected()["sequence"] > 0
        assert dialog.history.count() == 3
        dialog.change_revision(1)
        drain(app, dialog)
        assert dialog.state["revision"] and dialog.open_copy.isEnabled()
        assert not dialog.revise.isEnabled() and not dialog.add.isEnabled()
        dialog.open_copy.click()
        drain(app, dialog)
        assert opened[0][0] == str(files[3])
        raw = files[3].read_bytes()
        assert opened[0][1]["sha256"] == hashlib.sha256(raw).hexdigest()
        assert decode(raw)[1].name == "Revised structural model"
        assert files[0].read_bytes() == initial
        assert editor.name.text() == "Latest edit" and editor.result_project is None
        files[2].write_bytes(initial)
        dialog.change_revision(0)
        drain(app, dialog)
        assert "changed" in dialog.status.text().lower()
        assert dialog.state is None and dialog.selected() is None
        assert not dialog.review.isEnabled() and not dialog.add.isEnabled()
    finally:
        dialog.close()
        editor.close()


def test_invalid_editor_cannot_publish(desktop, tmp_path, monkeypatch):
    app, ui = desktop
    target = tmp_path / "new.valinor"
    monkeypatch.setattr(ui.Q.QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))

    def invalid():
        raise ValueError("Stale mesh")

    dialog = ui.ProjectDialog(current=invalid)
    dialog.create.click()
    assert "Stale mesh" in dialog.status.text() and dialog.task is None
    assert not target.exists()
    dialog.close()


def test_launch_rechecks_file_and_restricts_route(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(launch, "_child", lambda *args: launched.append(args))
    model = tmp_path / "sample.json"
    model.write_bytes(MODAL.read_bytes())
    with pytest.raises(ValueError, match="changed"):
        launch.open_file(model, "a" * 64)
    with pytest.raises(ValueError, match="corresponding"):
        launch.launch_copy(model, {"kind": "workflow"})
    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    launch.launch_copy(model, {"kind": "solid_eigen", "sha256": digest})
    assert launched == [(str(model), "--expected", digest)]


@pytest.mark.parametrize("filename", ["tension.json", "tension-mesh-project.json"])
def test_classic_model_launch(filename, monkeypatch):
    tk = pytest.importorskip("tkinter")
    from anvil import gui

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk needs a desktop")
    root.withdraw()
    windows = []
    original = gui.AnvilWorkbench

    def make_window(parent):
        windows.append(original(parent))
        return windows[-1]

    monkeypatch.setattr(gui, "AnvilWorkbench", make_window)
    monkeypatch.setattr(tk, "Tk", lambda: root)
    monkeypatch.setattr(root, "mainloop", root.update_idletasks)
    path = EXAMPLES / filename
    try:
        launch.open_file(path)
        window = windows[0]
        kind, model = decode(path.read_bytes())
        assert not window.busy and window.result is None
        if kind == "plane_stress":
            assert window.case == model
        else:
            assert window.mesh_panel.mesh == model.mesh
            assert window.input_tabs.select() == str(window.mesh_panel)
    finally:
        root.destroy()


@pytest.mark.parametrize("path,analysis", [
    (ROOT / "tests/fixtures/solid_native/request.json", "Static"),
    (MODAL, "Modal"),
    (EXAMPLES / "buckling-solid.json", "Linear buckling"),
    (ROOT / "tests/fixtures/nonlinear_native/elastic/request.json", "Nonlinear static"),
    (PROJECT, None),
])
def test_editor_launch_no_preset_or_job(desktop, path, analysis, monkeypatch):
    pytest.importorskip("pyvistaqt")
    from anvil.solid_qt_ui import SolidWorkbench

    app, ui = desktop
    monkeypatch.setattr(SolidWorkbench, "start_job", lambda *a, **kw: pytest.fail("Unexpected solve"))
    monkeypatch.setattr(SolidWorkbench, "load_vulcan_preset", lambda *a, **kw: pytest.fail("Preset"))
    kind, model = decode(path.read_bytes())
    window = SolidWorkbench(startup_preset=False)
    try:
        launch.show_solid(window, kind, model)
        window.show()
        app.processEvents()
        assert window.mesh is not None and not window.busy
        assert window._pending_preset is None and not window.value("step")
        assert "vulcan-preview" not in window.plotter.actors
        assert any("VALINOR" in action.text() for _, action in window.workflow_actions)
        if analysis:
            assert window.value("analysis") == analysis
            saved = window.solid_document()
            assert saved.model_dump(mode="json") == model.model_dump(mode="json")
        else:
            assert window.mesh == model.mesh
    finally:
        window.close()
        app.processEvents()
