"""Exercise real Qt settings and optional Qt/VTK routing; no live solver claimed."""

from pathlib import Path
import sys
from unittest.mock import patch
from PySide6 import QtWidgets as Q
from anvil.solid_nonlinear import SolidNonlinearRequest
from anvil.nonlinear_ui import NonlinearSettings
from anvil.io import case_digest, read_utf8_text

FIXTURE = Path(__file__).parent / "fixtures/nonlinear_native/plastic"


def rejected(call, fragment):
    try:
        call()
    except ValueError as exc:
        assert fragment in str(exc), str(exc)
    else:
        raise AssertionError("Invalid input accepted")


def settings(output):
    request = SolidNonlinearRequest.model_validate_json(read_utf8_text(FIXTURE / "request.json"))
    widget = NonlinearSettings()
    widget.load_request(request)
    assert widget.request(request.case) == request
    widget.show()
    Q.QApplication.processEvents()
    widget.grab().save(str(output / "nonlinear-settings.png"))
    widget.add_point()
    rejected(lambda: widget.request(request.case), "Complete both values")
    widget.curve.selectRow(widget.curve.rowCount() - 1)
    widget.remove_points()
    assert widget.request(request.case) == request
    for key, value, message in [
        ("maximum_increments", "1.5", "Invalid maximum increments"),
        ("initial_increment", "nan", "finite"),
        ("minimum_increment", "0.8", "minimum <= initial"),
        ("timeout_s", "0", "greater than 0"),
    ]:
        widget.fields[key].setText(value)
        rejected(lambda: widget.request(request.case), message)
        widget.load_request(request)
    widget.curve.setItem(1, 1, Q.QTableWidgetItem("0"))
    rejected(lambda: widget.request(request.case), "Plastic strain must increase")
    widget.load_request(request)
    widget.curve.setRowCount(1)
    rejected(lambda: widget.request(request.case), "at least two points")
    widget.curve.setRowCount(0)
    assert widget.request(request.case).plastic_curve == []
    pressure = request.case.model_copy(deep=True)
    from anvil.solids import SolidSurfaceLoad
    pressure.surface_loads = [SolidSurfaceLoad(region="xmax", pressure_pa=1)]
    rejected(lambda: widget.request(pressure), "pressure/follower")
    zero = request.case.model_copy(deep=True)
    zero.surface_loads = []
    zero.forces = []
    rejected(lambda: widget.request(zero), "nonzero dead forces")
    widget.close()


def workbench(output):
    from anvil import solid_qt_ui, solid_nonlinear
    from anvil.mystran_native import NativeCheckError
    request = SolidNonlinearRequest.model_validate_json(read_utf8_text(FIXTURE / "request.json"))
    window = solid_qt_ui.SolidWorkbench()
    window.timer.stop()  # Poll explicitly to exercise cancellation race boundaries.
    window.load_nonlinear_model(request)
    window.show()
    Q.QApplication.processEvents()
    assert window.active_nonlinear() == request
    assert window.loaded is None and window.eigen_loaded is None
    rejected(window.active_eigen, "Choose Modal or Linear buckling")
    window.geometry_dirty = True
    rejected(window.active_nonlinear, "Generate the changed geometry")
    window.geometry_dirty = False
    window.toolbox.setCurrentIndex(window.toolbox.count() - 1)
    Q.QApplication.processEvents()
    window.grab().save(str(output / "nonlinear-workbench.png"))
    saved = output / "model.json"
    with patch.object(Q.QFileDialog, "getSaveFileName", return_value=(str(saved), "")):
        window.save_model()
    assert SolidNonlinearRequest.model_validate_json(read_utf8_text(saved)) == request
    window.nonlinear_settings.fields["initial_increment"].setText("0.1")
    with patch.object(Q.QFileDialog, "getOpenFileName", return_value=(str(saved), "")):
        window.open_model()
    assert window.active_nonlinear() == request
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output)):
        window.export_input()
    decks = list(output.glob("*/model.inp"))
    assert len(decks) == 1 and "*STEP, NLGEOM" in decks[0].read_text()
    assert "*FREQUENCY" not in decks[0].read_text() and "*BUCKLE" not in decks[0].read_text()
    before = case_digest(window.active_nonlinear())
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(FIXTURE)), patch.object(window, "show_nonlinear_review") as show:
        window.open_run()
        assert show.call_args.args[0].increment_count == 2
    assert case_digest(window.active_nonlinear()) == before
    window.inputs["executable"].setText("chosen-ccx")
    targets = []
    # The native job returns historical native output for workflow testing only.
    with patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(solid_nonlinear, "solve_nonlinear", return_value=FIXTURE) as native, patch.object(window, "show_nonlinear_review") as show:
        window.solve()
        assert window.busy and window.job_action == "nonlinear"
        assert window.cancel_mesh_button.isEnabled()
        assert not window.nonlinear_settings.isEnabled()
        window.solve_nonlinear_ui()  # No duplicate submission while busy.
        assert len(targets) == 1
        targets.pop()()
        assert native.call_args.kwargs["executable"] == "chosen-ccx"
        assert native.call_args.args[0] == request
        assert native.call_args.args[0].case is not window.case
        assert native.call_args.args[0].case.mesh.nodes is not window.case.mesh.nodes
        window.poll()
        assert not window.busy and window.nonlinear_settings.isEnabled()
        assert show.call_args.args[0].request_sha256 == before
        assert window.loaded is None and window.eigen_loaded is None
        # A cancellation arriving just after completion must not auto-open review.
        show.reset_mock()
        window.solve()
        targets.pop()()
        window.cancel_mesh()
        window.poll()
        show.assert_not_called()
        assert "Cancellation requested" in window.statusBar().currentMessage()
    with patch.object(solid_qt_ui, "start_background", side_effect=targets.append), patch.object(solid_nonlinear, "solve_nonlinear", side_effect=NativeCheckError("cancelled", output / "failed")), patch.object(window, "show_nonlinear_review") as show, patch.object(window, "error") as error:
        window.solve()
        cancel = window.mesh_cancel
        window.cancel_mesh()
        assert cancel.is_set()
        targets.pop()()
        window.poll()
        assert not window.busy and window.nonlinear_settings.isEnabled()
        show.assert_not_called()
        assert error.call_args.args[0].directory == output / "failed"
        # Closing waits for cancellation rather than abandoning the worker.
        window.solve()
        cancel = window.mesh_cancel
        assert not window.close()
        assert window._closing and cancel.is_set()
        targets.pop()()
        window.poll()
        assert not window.isVisible()


if __name__ == "__main__":
    app = Q.QApplication.instance() or Q.QApplication([])
    output, mode = Path(sys.argv[1]), sys.argv[2]
    {"settings": settings, "workbench": workbench}[mode](output)
    print(f"nonlinear {mode} checks passed")
