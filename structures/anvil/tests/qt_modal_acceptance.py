"""Real Qt widgets, checked archives and opt-in Qt/VTK workbench lifecycle."""

import copy
import json
from pathlib import Path
import sys
from unittest.mock import patch
from PySide6 import QtWidgets as Q
from anvil.modal_ui import ModalParticipationDialog, ModalStudyDialog
from anvil.modal_study_archives import read_modal_study
from anvil.eigen_archives import read_eigen_run
from modal_test_support import extract_study


def review(output):
    root = extract_study(output)
    loaded = read_modal_study(root)
    dialog = ModalStudyDialog(loaded)
    dialog.show()
    Q.QApplication.processEvents()
    assert "criteria: met" in dialog.status.text()
    assert (
        dialog.table.rowCount() == 1 and dialog.table.item(0, 1).text() == "eigenspace"
    )
    dialog.transition.setCurrentIndex(0)
    assert "Tracking resolved: True" in dialog.detail.toPlainText()
    assert dialog.table.editTriggers() == Q.QAbstractItemView.EditTrigger.NoEditTriggers
    dialog.level.setCurrentIndex(0)
    child = dialog.checked_child()
    mass = ModalParticipationDialog(child, dialog)
    mass.show()
    Q.QApplication.processEvents()
    assert (
        "Physical mesh mass" in mass.status.text()
        and "Free-DOF reference mass" in mass.status.text()
    )
    assert mass.table.rowCount() == 4
    mass.table.setCurrentCell(1, 0)
    assert (
        "Mode 2" in mass.detail.toPlainText()
        and "sqrt(kg)" in mass.detail.toPlainText()
    )
    with patch.object(
        Q.QFileDialog, "getExistingDirectory", return_value=str(output / "csv")
    ):
        mass.export_csv()
        assert "exported" in mass.message.text()
        assert "Physical mesh mass" in mass.status.text()
        dialog.export_csv()
        assert "exported" in dialog.message.text()
        assert "criteria: met" in dialog.status.text()
    assert mass.grab().save(str(output / "modal-mass.png"))
    mass.reject()
    assert dialog.grab().save(str(output / "modal-study.png"))
    # A changed report must not be silently reused for either child view or export.
    report = copy.deepcopy(loaded["report"])
    report["application_version"] = "changed"
    (root / "run.json").write_text(json.dumps(report))
    with patch.object(Q.QMessageBox, "critical") as error:
        dialog.open_mass()
        assert "changed since" in error.call_args.args[2]
    dialog.reject()
    assert "pyvista" not in sys.modules


def workbench(output):
    from anvil.solid_qt_ui import SolidWorkbench
    from anvil.eigen_archives import export_eigen_vtu

    root = extract_study(output)
    loaded = read_modal_study(root)
    child = read_eigen_run(root / loaded["results"]["levels"][-1]["run_directory"])
    window = SolidWorkbench()
    window.timer.stop()
    errors = []
    window.error = lambda exc: errors.append(str(exc))
    window.show()
    window.load_eigen_review(child)
    Q.QApplication.processEvents()
    physical = copy.deepcopy(window.eigen_loaded["participation"])
    before = copy.deepcopy(window.eigen_loaded["result"])
    window.inputs["eigenmode"].setCurrentIndex(1)
    window.eigen_amplitude.setValue(0.05)
    window.toggle_eigen_animation()
    window.eigen_animation_tick()
    assert window.eigen_timer.isActive()
    window.toggle_eigen_animation()
    assert (
        window.eigen_loaded["participation"] == physical
        and window.eigen_loaded["result"] == before
    )
    assert window._eigen_surface.n_points > 0
    with patch("anvil.modal_ui.ModalParticipationDialog") as dialog:
        window.open_modal_mass_ui()
        assert dialog.call_args.args[0]["participation"] == physical
        dialog.return_value.exec.assert_called_once()
    request_file = output / "request.json"
    request_file.write_text(loaded["request"].model_dump_json())
    with (
        patch.object(
            Q.QFileDialog, "getOpenFileName", return_value=(str(request_file), "")
        ),
        patch.object(window, "start_job") as start,
    ):
        window.run_modal_study_ui()
        assert start.call_args.args[:2] == ("modal-study", loaded["request"])
    with (
        patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(root)),
        patch("anvil.modal_ui.ModalStudyDialog") as dialog,
    ):
        window.open_modal_study_ui()
        dialog.return_value.exec.assert_called_once()
    # Exercise actual child-window ownership and shutdown from a study review.
    study = ModalStudyDialog(loaded, window)
    with patch.object(Q.QMessageBox, "critical") as error:
        study.open_shapes()
        assert not error.called, error.call_args
    assert (
        len(study.child_windows) == 1
        and study.child_windows[0].eigen_loaded is not None
    )
    study.reject()
    assert not study.child_windows[0].isVisible()
    export_eigen_vtu(child["directory"], output / "mode.vtu", mode=2)
    window.invalidate_eigen()
    assert not window.eigen_timer.isActive() and window.eigen_loaded is None
    window.close()
    assert not errors, errors


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    app = Q.QApplication([])
    mode = sys.argv[2]
    (review if mode == "review" else workbench)(output)
    print(f"modal {mode} checks passed", flush=True)
