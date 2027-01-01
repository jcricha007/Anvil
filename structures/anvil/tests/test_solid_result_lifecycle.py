"""Active results must follow model edits and late cancellation on the desktop."""
from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")
from PySide6 import QtWidgets as Q
from anvil.solid_qt_ui import SolidWorkbench
from anvil.solid_archives import read_solid_run
from test_solids import archive, case


@pytest.mark.parametrize("action", ["mesh", "import", "cad-inspect", "solve", "eigen", "nonlinear"])
def test_late_cancel_preserves_active_model_and_review(action, tmp_path):
    cancel = Event()
    cancel.set()
    prior_mesh, prior_review = SimpleNamespace(provenance={}), object()
    replacement = {"kind": "volume", "value": object()}
    status = Mock()
    owner = SimpleNamespace(
        busy=True, mesh_cancel=cancel, messages=Queue(), _closing=False,
        mesh=prior_mesh, loaded=prior_review, controls=[Mock()],
        cancel_mesh_button=Mock(), menuBar=Mock(return_value=Mock()),
        statusBar=Mock(return_value=status), error=Mock(), set_mesh=Mock(),
        show_cad_inspection=Mock(), load_review=Mock(), load_eigen_review=Mock(),
        show_nonlinear_review=Mock(), inspector=Mock(),
        _skyfall_analysis_event=Mock(),
    )
    owner.messages.put((action, tmp_path, replacement, None))
    SolidWorkbench.poll(owner)
    assert owner.mesh is prior_mesh and owner.loaded is prior_review
    for method in (owner.set_mesh, owner.show_cad_inspection, owner.load_review,
                   owner.load_eigen_review, owner.show_nonlinear_review):
        method.assert_not_called()
    assert not owner.busy and owner.mesh_cancel is None
    owner.controls[0].setEnabled.assert_called_with(True)
    assert "Cancellation requested" in status.showMessage.call_args.args[0]
    assert str(tmp_path) in status.showMessage.call_args.args[0]
    if action == "mesh":
        assert owner._skyfall_mesh_outcome["success"] is False
    if action in {"solve", "eigen", "nonlinear"}:
        assert owner._skyfall_analysis_event.call_args.kwargs["success"] is False


@pytest.fixture
def reviewed_workbench(tmp_path, case, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = Q.QApplication.instance() or Q.QApplication([])
    window = SolidWorkbench(hosted=True)
    window.error = Mock()
    loaded = read_solid_run(archive(tmp_path, case))
    window.load_review(loaded)
    # A retained result can arrive before the first show. Let Qt create
    # the viewport and draw the queued result before exercising edits.
    window.show()
    app.processEvents()
    try:
        yield window, loaded
    finally:
        window.close()
        app.processEvents()


@pytest.mark.parametrize("key,value,needs_mesh", [
    ("size", "0.0125", True),
    ("E", "8e10", False),
    ("nu", "0.25", False),
])
def test_edit_removes_stale_contour_and_passed_result_label(reviewed_workbench, key, value, needs_mesh):
    window, loaded = reviewed_workbench
    assert window.loaded is loaded
    assert "Results:" in window.caption.text()
    assert any(window.tree.topLevelItem(i).text(0) == "Results"
               for i in range(window.tree.topLevelItemCount()))
    window.inputs[key].setText(value)
    window.inputs[key].textEdited.emit(value)
    assert window.loaded is None
    assert window.geometry_dirty is needs_mesh
    assert window.mesh == loaded["case"].mesh
    assert window.case.supports == loaded["case"].supports
    assert window.case.forces == loaded["case"].forces
    assert "Results:" not in window.caption.text()
    assert not any(window.tree.topLevelItem(i).text(0) == "Results"
                   for i in range(window.tree.topLevelItemCount()))
    assert not window.inspector.toPlainText()
    assert window.plotter.actors["body"].mapper.scalar_visibility is False
    window.error.assert_not_called()
    # The retained archive remains available for an explicit review after edits.
    assert read_solid_run(loaded["directory"])["case"] == loaded["case"]


def test_load_assignment_clears_previous_result_checks(reviewed_workbench):
    window, loaded = reviewed_workbench
    window.selected_region = next(iter(window.mesh.face_regions))
    window.add_load()
    window.error.assert_not_called()
    assert window.loaded is None and not window.geometry_dirty
    assert len(window.case.surface_loads) == len(loaded["case"].surface_loads) + 1
    assert not window.inspector.toPlainText()
    assert not any(window.tree.topLevelItem(i).text(0) == "Results"
                   for i in range(window.tree.topLevelItemCount()))
