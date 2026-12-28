"""Real widgets/actors and worker lifecycle. Native solver qualification is separate."""

from pathlib import Path
import sys
from unittest.mock import patch
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.assembly_review import AssemblyReview
from anvil.assembly_review_ui import AssemblyReviewDialog
from anvil.assemblies import BondedAssemblyCase
from anvil.io import case_digest

FIXTURE = Path(__file__).parent / "fixtures/assembly_native/two_material"


def review(output, spatial=False):
    before = {p.relative_to(FIXTURE): p.read_bytes() for p in FIXTURE.rglob("*") if p.is_file()}
    with patch("anvil.assemblies.solve_assembly", side_effect=AssertionError("Review must not solve")):
        snapshot = AssemblyReview(FIXTURE)
        dialog = AssemblyReviewDialog(snapshot)
        dialog.show()
        Q.QApplication.processEvents()
        assert dialog.bodies.rowCount() == 2 and dialog.bonds.rowCount() == 1
        assert dialog.bodies.editTriggers() == Q.QAbstractItemView.EditTrigger.NoEditTriggers
        dialog.bodies.setCurrentCell(1, 0)
        assert "right" in dialog.body_detail.toPlainText()
        assert "1000" in dialog.body_detail.toPlainText()
        assert "Force on left XYZ [N]: 1000" in dialog.bond_detail.toPlainText()
        assert "Force on right XYZ [N]: -1000" in dialog.bond_detail.toPlainText()
        assert dialog.grab().save(str(output / "assembly-review.png"))
        with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=""), patch.object(snapshot, "export_csv") as export:
            dialog.export_csv()
            export.assert_not_called()
        with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output)), patch.object(snapshot, "export_csv", side_effect=ValueError("changed")), patch.object(Q.QMessageBox, "critical") as error:
            dialog.export_csv()
            assert "changed" in error.call_args.args[2]
        with patch.object(Q.QFileDialog, "getSaveFileName", return_value=("", "")), patch.object(snapshot, "export_vtu") as export:
            dialog.export_vtu()
            export.assert_not_called()
        if spatial:
            dialog.tabs.setCurrentWidget(dialog.spatial_tab)
            dialog.create_spatial()
            Q.QApplication.processEvents()
            panel = dialog.spatial
            assert panel is not None
            expected = snapshot.spatial_data()
            np.testing.assert_array_equal(panel.plotter.actors["field"].mapper.dataset.cell_data["body_index"], expected["body_index"])
            panel.field.setCurrentIndex(2)
            panel.bond.setCurrentIndex(1)
            assert "bond" in panel.plotter.actors
            np.testing.assert_allclose(panel.plotter.actors["field"].mapper.dataset["ip_von_mises_pa"], expected["ip_von_mises_pa"].ravel())
            panel.element.setValue(snapshot.element_count-1)
            panel.gauss.setValue(4)
            probe = panel.probe.toPlainText()
            assert f"element {snapshot.element_count-1}, Gauss point 4" in probe
            assert expected["body_names"][expected["body_index"][-1]] in probe
            panel.scale.setValue(100)
            assert panel.probe.toPlainText() == probe
            np.testing.assert_allclose(panel.plotter.actors["bond"].mapper.dataset.points,
                panel.data["node_display_m"][panel.data["bond_nodes"][0]])
            panel.field.setCurrentIndex(1)
            panel.scale.setValue(0)
            np.testing.assert_allclose(panel.plotter.actors["field"].mapper.dataset.points, expected["node_reference_m"])
            panel.bond.setCurrentIndex(0)
            assert "bond" not in panel.plotter.actors
            panel.fit()
        else:
            assert "pyvista" not in sys.modules
            with patch.dict(sys.modules, {"anvil.assembly_spatial_ui": None}), patch.object(Q.QMessageBox, "critical") as error:
                dialog.create_spatial()
                error.assert_called_once()
                assert dialog.spatial is None
        dialog.reject()
        assert not dialog.isVisible()
        if spatial: assert panel._closed
    assert before == {p.relative_to(FIXTURE): p.read_bytes() for p in FIXTURE.rglob("*") if p.is_file()}


def workbench(output):
    from anvil import solid_qt_ui, assemblies, assembly_meshing
    from anvil.mystran_native import NativeCheckError

    window = solid_qt_ui.SolidWorkbench()
    window.timer.stop()
    case = BondedAssemblyCase.model_validate_json((FIXTURE / "request.json").read_text())
    # Loading an existing editable model is independent of the prepared assembly.
    window.set_mesh(case.mesh)
    window.case = case.mechanical_case()
    window.show()
    before = case_digest(window.active_case())
    window.inputs["executable"].setText("chosen-ccx")
    targets = []
    bar = output / "bar.json"
    import json
    bar.write_text(json.dumps(case.mesh.provenance["recipe"]))
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=("", "")), patch.object(window, "start_job") as start:
        window.run_assembly_ui()
        start.assert_not_called()
    invalid = output / "invalid.json"
    invalid.write_text('{"kind":"unsupported"}')
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(invalid), "")), patch.object(window, "error") as error:
        window.run_assembly_ui()
        error.assert_called_once()
        assert not window.busy
    for request_file, action, module, function in [(FIXTURE / "request.json", "assembly", assemblies, "solve_assembly"),
                                                 (bar, "assembly-bar", assembly_meshing, "run_bonded_bar")]:
        with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(request_file), "")), patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(module, function, return_value=FIXTURE) as run, patch("anvil.assembly_review_ui.AssemblyReviewDialog") as dialog:
            window.run_assembly_ui()
            assert window.busy and window.job_action == action
            assert window.mesh_cancel is not None and window.cancel_mesh_button.isEnabled()
            window.run_assembly_ui()
            assert len(targets) == 1
            targets.pop()()
            assert run.call_args.kwargs["executable"] == "chosen-ccx"
            assert run.call_args.kwargs["cancel_event"] is window.mesh_cancel
            window.poll()
            assert not window.busy
            dialog.return_value.exec.assert_called_once()
            assert case_digest(window.active_case()) == before
            dialog.reset_mock()
            window.run_assembly_ui()
            targets.pop()()
            window.cancel_mesh()
            window.poll()
            dialog.assert_not_called()
            assert "Cancellation requested" in window.statusBar().currentMessage()
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(FIXTURE)), patch("anvil.assembly_review_ui.AssemblyReviewDialog") as dialog:
        window.open_assembly_ui()
        dialog.return_value.exec.assert_called_once()
        assert case_digest(window.active_case()) == before
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(bar), "")), patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(assembly_meshing, "run_bonded_bar", side_effect=NativeCheckError("cancelled", output)), patch.object(window, "error") as error:
        window.run_assembly_ui()
        window.cancel_mesh()
        targets.pop()()
        window.poll()
        error.assert_called_once()
        assert case_digest(window.active_case()) == before
        window.run_assembly_ui()
        cancel = window.mesh_cancel
        assert not window.close()
        assert cancel.is_set() and window._closing
        targets.pop()()
        window.poll()
        assert not window.isVisible()


if __name__ == "__main__":
    app = Q.QApplication.instance() or Q.QApplication([])
    output, mode = Path(sys.argv[1]), sys.argv[2]
    if mode == "workbench": workbench(output)
    else: review(output, spatial=mode == "spatial")
    print(f"assembly {mode} checks passed")
