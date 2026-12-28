import copy
import json
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.prestressed_ui import PrestressedModalDialog
from anvil.prestressed_archives import read_prestressed_run
from prestressed_test_support import extract_prestressed


def review(output):
    root = extract_prestressed(output)
    loaded = read_prestressed_run(root)
    dialog = PrestressedModalDialog(loaded)
    dialog.show()
    Q.QApplication.processEvents()
    assert dialog.table.rowCount() == 4
    assert "Preload source SHA-256" in dialog.detail.toPlainText()
    assert "minimum_scaled_cholesky_pivot" in dialog.detail.toPlainText()
    with patch.object(
        Q.QFileDialog, "getExistingDirectory", return_value=str(output / "csv")
    ):
        dialog.export_csv()
        assert "exported" in dialog.message.text()
    with patch("anvil.prestressed_ui.ModalParticipationDialog") as mass:
        dialog.open_mass()
        mass.return_value.exec.assert_called_once()
        assert mass.call_args.args[0]["participation"]["passed"]
    with patch("anvil.nonlinear_review_ui.NonlinearReviewDialog") as preload:
        dialog.open_preload()
        preload.return_value.exec.assert_called_once()
    assert dialog.grab().save(str(output / "prestressed-review.png"))
    report = dict(loaded["report"], application_version="changed")
    (root / "run.json").write_text(json.dumps(report))
    with patch.object(Q.QMessageBox, "critical") as error:
        dialog.open_mass()
        assert "changed since review" in error.call_args.args[2]
    dialog.reject()
    assert "pyvista" not in sys.modules


def workbench(output):
    from anvil.solid_qt_ui import SolidWorkbench

    root = extract_prestressed(output)
    loaded = read_prestressed_run(root)
    window = SolidWorkbench()
    window.timer.stop()
    errors = []
    window.error = lambda exc: errors.append(str(exc))
    window.show()
    window.load_eigen_review(loaded)
    Q.QApplication.processEvents()
    result = copy.deepcopy(window.eigen_loaded["result"])
    base = np.array(loaded["case"].mesh.nodes) + np.array(
        result["preload_displacement_m"]
    )
    np.testing.assert_allclose(window.eigen_base_points(), base, atol=1e-14)
    window.inputs["eigenmode"].setCurrentIndex(1)
    window.eigen_amplitude.setValue(0)
    np.testing.assert_allclose(window._eigen_surface.points, base, atol=1e-14)
    window.eigen_amplitude.setValue(0.01)
    expected = base + 0.01 * np.array(result["modes"][1]["shape_unit_peak"])
    np.testing.assert_allclose(window._eigen_surface.points, expected, atol=1e-14)
    window.toggle_eigen_animation()
    window.eigen_animation_tick()
    assert window.eigen_timer.isActive()
    window.toggle_eigen_animation()
    assert window.eigen_loaded["result"] == result
    assert "physical preload" in window.caption.text()
    # Qt's offscreen platform has no QOpenGLWidget context. It still exercises
    # real controls, mode geometry and routing; capture requires a live display.
    if Q.QApplication.platformName() != "offscreen":
        window.plotter.render()
        Q.QApplication.processEvents()
        window.plotter.screenshot(str(output / "prestressed-shape.png"))
    window.export_eigen_vtu_ui(output / "prestressed-mode.vtu")
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(root)):
        window.open_run()
        assert window.eigen_loaded["result"] == result
    path = output / "request.json"
    path.write_text(loaded["request"].model_dump_json())
    with (
        patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(path), "")),
        patch.object(window, "start_job") as start,
    ):
        window.run_prestressed_request_ui()
        assert start.call_args.args == ("prestressed-modal", loaded["request"])
    with (
        patch.object(
            Q.QFileDialog,
            "getExistingDirectory",
            return_value=str(loaded["preload"]["directory"]),
        ),
        patch.object(window, "start_job") as start,
    ):
        window.run_prestressed_from_archive_ui()
        assert start.call_args.args[0] == "prestressed-modal"
        assert (
            start.call_args.args[1].source_manifest_sha256
            == loaded["report"]["preload_manifest_sha256"]
        )
    with (
        patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(root)),
        patch("anvil.prestressed_ui.PrestressedModalDialog") as dialog,
    ):
        window.open_prestressed_ui()
        dialog.return_value.exec.assert_called_once()
    # Finished-but-cancelled results are retained without opening a modal dialog.
    event = Event()
    event.set()
    window.mesh_cancel = event
    window.busy = True
    window.messages.put(("prestressed-modal", root, loaded, None))
    with patch("anvil.prestressed_ui.PrestressedModalDialog") as dialog:
        window.poll()
        dialog.assert_not_called()
    assert "Cancellation requested" in window.statusBar().currentMessage()
    parent = PrestressedModalDialog(loaded, window)
    with patch.object(Q.QMessageBox, "critical") as error:
        parent.open_shapes()
        assert not error.called, error.call_args
    assert len(parent.child_windows) == 1
    parent.reject()
    assert not parent.child_windows[0].isVisible()
    window.close()
    assert not errors, errors


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True, exist_ok=True)
    app = Q.QApplication([])
    mode = sys.argv[2]
    (review if mode == "review" else workbench)(output)
    print(f"prestressed {mode} checks passed", flush=True)
