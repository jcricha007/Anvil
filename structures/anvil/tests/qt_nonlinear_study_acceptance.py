"""Synthetic reports test widgets/routing only; native qualification is separate."""

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
from PySide6 import QtCore as C, QtTest, QtWidgets as Q
from anvil.io import case_digest
from anvil.nonlinear_studies import NonlinearStudyRequest, compare_series
from anvil.nonlinear_study_ui import NonlinearStudyDialog


def test_data(output):
    source = Path(__file__).parents[1] / "examples/nonlinear-study-elastic.json"
    request = NonlinearStudyRequest.model_validate_json(source.read_text())
    request.tolerance_relative = 1e-6
    rows = [dict(mesh_size_m=.025/1.5**i, elements=10*2**i, increment_cap=.5/2**i,
                 maximum_accepted_increment=.5/2**i, accepted_increments=2**(i+1),
                 end_displacement_m=.006 + 1e-7*i, run_directory=f"solves/nonlinear-test-{i}",
                 request_sha256=str(i)*64, max_ip_von_mises_pa=1e6,
                 max_equivalent_plastic_strain=0, minimum_deformation_jacobian=1.01,
                 cutback_attempts=0) for i in range(3)]
    result = dict(mesh=compare_series(request, rows, "mesh"),
                  increment=compare_series(request, rows, "increment"),
                  criteria_met=False, warnings=["Synthetic UI test data, not a native result."])
    report = dict(request_sha256=case_digest(request), completed=True, passed=False, results=result)
    return dict(directory=output, request=request, report=report, results=result)


def review(output):
    data = test_data(output)
    dialog = NonlinearStudyDialog(data)
    dialog.show()
    Q.QApplication.processEvents()
    assert "Overall sensitivity criteria: not met" in dialog.status.text()
    assert dialog.table.currentRow() == 2
    point = dialog.plot.plot_geometry()[2][0]
    QtTest.QTest.mouseClick(dialog.plot, C.Qt.MouseButton.LeftButton, pos=point.toPoint())
    assert dialog.table.currentRow() == 0 and dialog.plot.selected == 1
    assert "nonlinear-test-0" in dialog.detail.toPlainText()
    dialog.series.setCurrentIndex(1)
    assert dialog.table.currentRow() == 2
    assert list(dialog.plot.x) == [.5, .25, .125]
    dialog.table.setCurrentCell(1, 0)
    assert dialog.plot.selected == 2
    assert dialog.table.editTriggers() == Q.QAbstractItemView.EditTrigger.NoEditTriggers
    assert dialog.detail.isReadOnly()
    # Native homogeneous stretch can differ only by roundoff between meshes.
    # That must appear flat, while preserving the exact physical samples.
    values = [.006000000000000001, .005999999999999999, .006]
    dialog.plot.set_series([.025, .01666667, .01111111], values, "Mesh size [m]", "End U [m]", 2)
    _, limits, points = dialog.plot.plot_geometry()
    assert max(p.y() for p in points) - min(p.y() for p in points) < 1
    assert len({f"{limits[1][0] + i*(limits[1][1]-limits[1][0])/4:.6g}" for i in range(5)}) == 5
    assert list(dialog.plot.y) == values
    dialog.select_row(1)
    Q.QApplication.processEvents()
    assert dialog.grab().save(str(output / "study-review.png"))
    with patch("anvil.nonlinear_study_ui.checked_study_snapshot", return_value=data) as checked, patch("anvil.nonlinear_review.NonlinearReview", return_value=SimpleNamespace(request_sha256="1"*64)) as child, patch("anvil.nonlinear_review_ui.NonlinearReviewDialog") as child_dialog:
        dialog.open_child()
        checked.assert_called_once_with(output, data["report"])
        child.assert_called_once_with(output / "solves/nonlinear-test-1")
        child_dialog.return_value.exec.assert_called_once()
    with patch("anvil.nonlinear_study_ui.checked_study_snapshot", side_effect=ValueError("changed")), patch.object(Q.QMessageBox, "critical") as error:
        dialog.open_child()
        assert "changed" in error.call_args.args[2]
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=""), patch("anvil.nonlinear_study_ui.export_nonlinear_study_csv") as export:
        dialog.export_csv()
        export.assert_not_called()
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output)), patch("anvil.nonlinear_study_ui.export_nonlinear_study_csv", side_effect=ValueError("changed")) as export, patch.object(Q.QMessageBox, "critical") as error:
        dialog.export_csv()
        assert export.call_args.kwargs["expected_report"] == data["report"]
        error.assert_called_once()
    dialog.reject()
    assert not dialog.isVisible()
    assert "pyvista" not in sys.modules


def workbench(output):
    from anvil import solid_qt_ui, nonlinear_studies, nonlinear_study_archives
    from anvil.solid_nonlinear import SolidNonlinearRequest
    from anvil.mystran_native import NativeCheckError

    data = test_data(output)
    request_file = output / "study.json"
    request_file.write_text(data["request"].model_dump_json())
    fixture = Path(__file__).parent / "fixtures/nonlinear_native/plastic/request.json"
    window = solid_qt_ui.SolidWorkbench()
    window.timer.stop()
    window.load_nonlinear_model(SolidNonlinearRequest.model_validate_json(fixture.read_text()))
    window.show()
    before = case_digest(window.active_nonlinear())
    window.inputs["executable"].setText("chosen-ccx")
    targets = []
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=("", "")), patch.object(window, "start_job") as start:
        window.run_nonlinear_study_ui()
        start.assert_not_called()
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(fixture), "")), patch.object(window, "error") as error:
        window.run_nonlinear_study_ui()
        error.assert_called_once()
        assert not window.busy
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(request_file), "")), patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(nonlinear_studies, "run_nonlinear_study", return_value=(output, data["report"])) as run, patch.object(nonlinear_study_archives, "read_nonlinear_study", return_value=data), patch("anvil.nonlinear_study_ui.NonlinearStudyDialog") as dialog:
        window.run_nonlinear_study_ui()
        assert window.busy and window.job_action == "nonlinear-study"
        assert window.mesh_cancel is not None and window.cancel_mesh_button.isEnabled()
        window.run_nonlinear_study_ui()
        assert len(targets) == 1
        targets.pop()()
        assert run.call_args.kwargs["executable"] == "chosen-ccx"
        assert run.call_args.kwargs["cancel_event"] is window.mesh_cancel
        window.poll()
        assert not window.busy
        dialog.return_value.exec.assert_called_once()
        assert case_digest(window.active_nonlinear()) == before
        dialog.reset_mock()
        window.run_nonlinear_study_ui()
        targets.pop()()
        window.cancel_mesh()
        window.poll()
        dialog.assert_not_called()
        assert "Cancellation requested" in window.statusBar().currentMessage()
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output)), patch.object(nonlinear_study_archives, "read_nonlinear_study", return_value=data), patch("anvil.nonlinear_study_ui.NonlinearStudyDialog") as dialog:
        window.open_nonlinear_study_ui()
        dialog.return_value.exec.assert_called_once()
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(request_file), "")), patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(nonlinear_studies, "run_nonlinear_study", side_effect=NativeCheckError("cancelled", output)), patch.object(window, "error") as error:
        window.run_nonlinear_study_ui()
        window.cancel_mesh()
        targets.pop()()
        window.poll()
        error.assert_called_once()
        assert case_digest(window.active_nonlinear()) == before
        window.run_nonlinear_study_ui()
        cancel = window.mesh_cancel
        assert not window.close()
        assert cancel.is_set() and window._closing
        targets.pop()()
        window.poll()
        assert not window.isVisible()


if __name__ == "__main__":
    app = Q.QApplication.instance() or Q.QApplication([])
    output, mode = Path(sys.argv[1]), sys.argv[2]
    {"review": review, "workbench": workbench}[mode](output)
    print(f"nonlinear study {mode} checks passed")
