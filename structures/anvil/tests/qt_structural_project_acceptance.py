import copy
import json
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.structural_project_ui import StructuralProjectEditor, StructuralProjectReview
from anvil.structural_project_runs import read_structural_project_run
from anvil.structural_projects import StructuralProject
from structural_project_test_support import extract_project


def controls(output):
    root = extract_project(output)
    loaded = read_structural_project_run(root)
    editor = StructuralProjectEditor(loaded["project"])
    editor.show()
    Q.QApplication.processEvents()
    editor.duplicate()
    editor.case_name.setText("Edited")
    editor.boundaries.item(editor.boundaries.rowCount() - 1, 2).setText("0.000007")
    editor.materials.item(0, 2).setText("80000000000")
    editor.bonds.item(0, 0).setText("Edited_bond")
    p = editor.project()
    assert p.cases[-1].name == "Edited" and p.cases[-1].boundaries[
        -1
    ].displacement_m == (7e-6, None, None)
    assert p.cases[0] == loaded["project"].cases[0]
    assert (
        p.bodies[0].material.young_modulus_pa == 80e9
        and p.bonds[0].name == "Edited_bond"
    )
    path = output / "edited.json"
    with patch.object(Q.QFileDialog, "getSaveFileName", return_value=(str(path), "")):
        editor.save()
    assert StructuralProject.model_validate_json(path.read_text()) == p
    editor.bonds.removeRow(0)
    editor.validate_ui()
    assert "Valid project:" not in editor.message.text()
    assert editor.grab().save(str(output / "structural-editor.png"))
    buttons = Q.QMessageBox.StandardButton
    with patch.object(Q.QMessageBox, "question", side_effect=[buttons.Cancel, buttons.Discard]) as ask:
        editor.reject()
        assert editor.isVisible()
        editor.reject()
        assert not editor.isVisible() and ask.call_count == 2
    dialog = StructuralProjectReview(loaded)
    dialog.show()
    Q.QApplication.processEvents()
    assert dialog.table.rowCount() == 6
    index = next(
        i
        for i in range(dialog.monitor.count())
        if dialog.monitor.itemData(i) == ("Extension", "Actuator")
    )
    dialog.monitor.setCurrentIndex(index)
    dialog.plot_response()
    line = dialog.figure.axes[0].lines[0]
    np.testing.assert_allclose(line.get_xdata(), [2.5e-6, 5e-6])
    np.testing.assert_allclose(line.get_ydata(), [1312.5, 2625], rtol=2e-6)
    dialog.axis.setCurrentIndex(1)
    assert not dialog.figure.axes[0].lines
    dialog.axis.setCurrentIndex(0)
    assert "Actuator" in dialog.detail.toPlainText()
    with patch.object(
        Q.QFileDialog, "getExistingDirectory", return_value=str(output / "csv")
    ):
        dialog.csv()
    assert dialog.message.text().startswith("Exported "), dialog.message.text()
    with patch.object(
        Q.QFileDialog,
        "getSaveFileName",
        return_value=(str(output / "selected.vtu"), ""),
    ):
        dialog.vtu()
    assert (output / "selected.vtu").is_file(), dialog.message.text()
    assert dialog.grab().save(str(output / "structural-review.png"))
    (root / "run.json").write_text(
        json.dumps(dict(loaded["report"], application_version="changed"))
    )
    with patch.object(
        Q.QFileDialog, "getExistingDirectory", return_value=str(output / "csv")
    ):
        dialog.csv()
    assert "changed since review" in dialog.message.text()
    dialog.reject()


def workbench(output):
    from anvil.solid_qt_ui import SolidWorkbench
    from anvil.structural_spatial_ui import DisplacementSpatialWindow

    root = extract_project(output)
    loaded = read_structural_project_run(root)
    window = SolidWorkbench()
    window.timer.stop()
    errors = []
    window.error = lambda e: errors.append(str(e))
    window.show()
    Q.QApplication.processEvents()
    with (
        patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(root)),
        patch("anvil.structural_project_ui.StructuralProjectReview") as review,
    ):
        window.open_run()
        review.return_value.exec.assert_called_once()
    path = root / "request.json"
    with (
        patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(path), "")),
        patch.object(window, "show_structural_editor") as show,
    ):
        window.edit_structural_project_ui()
        assert show.call_args.args[0] == loaded["project"]
    with (
        patch("anvil.structural_project_ui.StructuralProjectEditor") as editor,
        patch.object(window, "start_job") as start,
    ):
        editor.return_value.exec.return_value = Q.QDialog.DialogCode.Accepted
        editor.return_value.result_project = loaded["project"]
        window.show_structural_editor(loaded["project"])
        assert start.call_args.args == ("structural-project", loaded["project"])
    with patch("anvil.solid_qt_ui.start_background"):
        window.start_job("structural-project", loaded["project"])
        assert (
            window.busy
            and not window.menuBar().isEnabled()
            and window.mesh_cancel is not None
        )
        window.cancel_mesh()
        assert window.mesh_cancel.is_set()
    window.messages.put(("structural-project", root, loaded, None))
    with patch("anvil.structural_project_ui.StructuralProjectReview") as review:
        window.poll()
        review.assert_not_called()
    assert not window.busy and window.menuBar().isEnabled()
    assert "Cancellation requested" in window.statusBar().currentMessage()
    window.mesh_cancel = Event()
    window.messages.put(("structural-project", root, loaded, None))
    with patch("anvil.structural_project_ui.StructuralProjectReview") as review:
        window.poll()
        review.return_value.exec.assert_called_once()
    child = loaded["children"][1]
    result = copy.deepcopy(child["result"])
    spatial = DisplacementSpatialWindow(child, window)
    spatial.show()
    Q.QApplication.processEvents()
    spatial.scale.setValue(100)
    np.testing.assert_allclose(
        spatial.grid.points,
        np.asarray(child["case"].mesh.nodes)
        + 100 * np.asarray(result["displacement_m"]),
    )
    spatial.field.setCurrentIndex(1)
    assert spatial.plot_options["n_colors"] == 1
    assert "Uniform at display precision" in spatial.caption.text()
    np.testing.assert_array_equal(
        spatial.grid.cell_data[spatial.field.currentText()],
        np.max(result["ip_von_mises_pa"], axis=1),
    )
    assert child["result"] == result
    if Q.QApplication.platformName() != "offscreen":
        spatial.plotter.render()
        Q.QApplication.processEvents()
        spatial.plotter.screenshot(str(output / "structural-shape.png"))
    spatial.close()
    window.close()
    assert not errors, errors


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    app = Q.QApplication([])
    mode = sys.argv[2]
    (controls if mode == "controls" else workbench)(output)
    print(f"structural {mode} checks passed", flush=True)
