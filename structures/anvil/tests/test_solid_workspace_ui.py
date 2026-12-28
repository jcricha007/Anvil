"""Exercise stage changes against real Qt forms and an archived solid."""

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")
from PySide6 import QtCore, QtWidgets as Q

from anvil.solid_archives import read_solid_run
from anvil.solid_qt_ui import SolidWorkbench
from test_solids import archive, case


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.chdir(tmp_path)
    app = Q.QApplication.instance() or Q.QApplication([])
    w = SolidWorkbench(hosted=True)
    errors = []
    w.error = errors.append
    w.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    w.resize(1120, 720)
    w.show()
    app.processEvents()
    try:
        yield w
        assert not errors
    finally:
        w.close()
        app.processEvents()


def test_stage_navigation_and_secondary_tools(window):
    w = window
    assert list(w.stage_buttons) == ["Geometry", "Mesh", "Setup", "Solve", "Results"]
    for name, tab in w.stage_buttons.items():
        tab.click()
        Q.QApplication.processEvents()
        assert tab.isChecked() and not w.more_button.isChecked()
        assert sum(button.isChecked() for button in w.stage_buttons.values()) == 1
        assert w.toolbox.currentWidget().horizontalScrollBar().maximum() == 0
        assert tab.isVisible(), name
    assert not w.export_row.isVisible()
    for action in w.more_button.menu().actions():
        if action.isSeparator():
            break
        action.trigger()
        assert w.more_button.isChecked()
        assert action.text() in w.toolbox.itemText(w.toolbox.currentIndex())
    w.focus_action.setChecked(True)
    assert not w.model_panel.isVisible()
    w.stage_buttons["Geometry"].click()
    assert w.model_panel.isVisible()
    w.inputs["shape"].setCurrentText("cylinder")
    assert w.inputs["radius"].isVisible() and not w.inputs["width"].isVisible()
    assert not w.cad_path_row.isVisible()
    w.inputs["shape"].setCurrentText("step")
    assert w.cad_path_row.isVisible() and not w.inputs["radius"].isVisible()


def test_load_and_analysis_controls_follow_current_case(window, case):
    w = window
    w.set_mesh(case.mesh)
    w.fixed(case)
    w.stage_buttons["Setup"].click()
    assert w.fix_button.isEnabled() and w.load_button.isEnabled()
    w.inputs["fz"].setText("-42")
    w.inputs["loadtype"].setCurrentText("Inward pressure")
    assert w.inputs["pressure"].isVisible()
    assert not any(w.inputs[key].isVisible() for key in ("fx", "fy", "fz"))
    w.inputs["loadtype"].setCurrentText("Total vector force")
    assert w.inputs["fz"].isVisible() and w.value("fz") == "-42"
    assert not w.inputs["pressure"].isVisible()
    w.stage_buttons["Solve"].click()
    assert w.solve_button.isEnabled()
    assert not w.inputs["density"].isVisible()
    w.inputs["analysis"].setCurrentText("Linear buckling")
    assert w.inputs["eigenmodes"].isVisible() and not w.inputs["density"].isVisible()
    w.inputs["analysis"].setCurrentText("Modal")
    assert w.inputs["density"].isVisible() and w.modal_clear.isVisible()
    assert not w.solve_button.isEnabled()
    w.modal_clear.click()
    w.refresh_workflow()
    assert w.case.supports == case.supports
    assert not w.case.forces and not w.case.surface_loads
    assert not w.modal_clear.isVisible() and w.solve_button.isEnabled()
    w.inputs["analysis"].setCurrentText("Nonlinear static")
    assert w.nonlinear_link.isVisible() and not w.inputs["eigenmodes"].isVisible()
    w.nonlinear_link.click()
    assert w.nonlinear_settings.isVisible()


def test_result_review_and_invalidation(window, tmp_path, case):
    w = window
    w.inputs["analysis"].setCurrentText("Modal")
    w.load_review(read_solid_run(archive(tmp_path, case)))
    assert w.stage_buttons["Results"].isChecked()
    assert w.value("analysis") == "Static"
    assert "Max displacement" in w.result_summary.text()
    assert "Unaveraged" in w.result_summary.text()
    assert w.field.isVisible() and w.export_row.isVisible()
    w.tree_toggle.click()
    w.details_toggle.click()
    assert w.tree.isVisible() and w.inspector.isVisible()
    w.reset_workspace_layout()
    assert not w.tree.isVisible() and not w.inspector.isVisible()
    w.inputs["analysis"].setCurrentText("Modal")
    assert not w.field.isVisible() and not w.export_row.isVisible()
    assert "Max displacement" not in w.result_summary.text()
    assert not w.details_toggle.isVisible() and not w.inspector.toPlainText()
    w.inputs["size"].textEdited.emit("0.1")
    w.stage_buttons["Solve"].click()
    assert not w.solve_button.isEnabled()
    assert "geometry changed" in w.solve_summary.text().lower()


def test_job_controls_and_recovery(window, case, monkeypatch):
    w = window
    monkeypatch.setattr("anvil.solid_qt_ui.start_background", lambda worker: None)
    w.start_job("solve", case)
    assert all(not tab.isEnabled() for tab in w.stage_buttons.values())
    assert not w.more_button.isEnabled() and not w.workflow_button.isEnabled()
    assert w.cancel_mesh_button.isVisible() and w.cancel_mesh_button.isEnabled()
    w.cancel_mesh_button.click()
    assert w.mesh_cancel.is_set()
    w.messages.put(("solve", None, None, None))
    w.poll()
    w.refresh_workflow()
    assert not w.cancel_mesh_button.isVisible()
    assert all(tab.isEnabled() for tab in w.stage_buttons.values())
    assert not w.solve_button.isEnabled() and not w.quality_button.isEnabled()


def test_pressure_preview_and_explicit_static_transfer(window, case, monkeypatch):
    from types import SimpleNamespace
    w = window
    w.set_mesh(case.mesh)
    w.fixed(case)
    ui = w.loads_ui
    source = dict(id="test", revision="1", evidence="run")
    current = dict(source)
    w._skyfall_design_bridge = SimpleNamespace(pressure_source=lambda: current)
    packet = dict(points_m=case.mesh.nodes[:3], triangles=[[0, 1, 2]],
                  absolute_pressure_pa=[101320, 101325, 101335], reference_pressure_pa=101325)
    ui.show_preview(dict(packet=packet, mapped=case), source)
    assert "cfd-pressure" in w.plotter.actors and w.case is case
    monkeypatch.setattr(Q.QMessageBox, "question", lambda *a: Q.QMessageBox.No)
    ui.transfer()
    assert w.case is case and ui.preview
    monkeypatch.setattr(Q.QMessageBox, "question", lambda *a: Q.QMessageBox.Yes)
    current["revision"] = "2"
    ui.transfer()
    assert w.case is case and "changed" in ui.feedback.text()
    current["revision"] = "1"
    ui.transfer()
    assert w.case is not case and w.case.forces == case.forces
    assert ui.preview is None and "cfd-pressure" not in w.plotter.actors
    ui.kind.setCurrentText("Point force")
    ui.node.setText("2")
    ui.vectors["Point force"][0].setText("8")
    ui.apply()
    assert "Point force added" in ui.feedback.text()
    assert w.case.forces != case.forces


def test_component_assignment_is_scoped_to_named_body(window, case):
    w = window
    link = dict(E=32e9, nu=.24, density=2380, reference=dict(revision=1), name="verified card")
    w.set_component_links({"Spar_1_Right": link})
    mesh = case.mesh.model_copy(deep=True)
    mesh.provenance = dict(cad_sha256="a"*64, selected_body_index=0,
                           cad_inspection=dict(source_sha256="a"*64, bodies=[dict(component="Spar_1_Right")]))
    w.set_mesh(mesh)
    w.fixed(case.model_copy(update={"mesh": mesh}))
    w.apply_component()
    assert w.active_case().material.name == link["name"]
    assert w.active_case().material.young_modulus_pa == link["E"]
    assert float(w.loads_ui.density.text()) == link["density"]
    w.set_mesh(case.mesh)
    assert w.applied_component is None and w._skyfall_static_material is None
    assert w.component_button.isHidden() and not w.value("E")


def test_airframe_load_path_preview_is_isolated_and_invalidated(window, case, tmp_path):
    from hashlib import sha256
    import time
    from anvil.airframe_path_ui import LoadPathDialog

    w = window
    w.set_mesh(case.mesh)
    w.fixed(case)
    file = tmp_path/"axis.step"
    file.write_bytes(b"inspected geometry identity")
    w.cad_binding = w.cad_source()[:3]
    w.cad_sha = sha256(file.read_bytes()).hexdigest()
    w._path_datum = dict(file=str(file), sha256=w.cad_sha, channels=[
        dict(key="Spar_2_Right", stock=True, start_m=[.1,0,0], end_m=[.2,.4,.01]),
        dict(key="Spar_2_Left", stock=False)])
    w.set_component_links({"Spar_2_Right": dict(name="Test card r1", E=64e9, nu=.27, density=2400)})
    d = LoadPathDialog(w)
    d.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    d.show()

    def preview():
        d.preview_button.click()
        start = time.monotonic()
        while d.busy and time.monotonic()-start < 35:
            Q.QApplication.processEvents()
            time.sleep(.02)
        assert not d.busy, d.status.text()

    try:
        assert d.datum.count() == 2
        d.datum.setCurrentIndex(1)
        d.foundry.setChecked(True)
        d.dual.setChecked(True)
        d.fields["gravity"].setText("0,0,-9.81")
        preview()
        assert d.solve_button.isEnabled(), d.status.text()
        preview_case = d.value["case"]
        assert preview_case.bodies[2].name == "Spar_2_Right"
        assert preview_case.bodies[2].material.young_modulus_pa == 64e9
        assert preview_case.body_acceleration.density_kg_m3["Spar_2_Right"] == 2400
        assert len(preview_case.surface_loads) == 2
        assert d.plotter.actors and w.case is case
        d.fields["skin"].setText("4")
        assert not d.solve_button.isEnabled() and not d.value
        file.write_bytes(b"replacement geometry")
        preview()
        assert "revision changed" in d.status.text() and not d.solve_button.isEnabled()
        assert w.case is case
    finally:
        d.reject()
        Q.QApplication.processEvents()
