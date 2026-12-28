from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch, Mock
import sys
import numpy as np
from PySide6 import QtWidgets as Q
from test_forced_dynamics_archives import unpack
from anvil.forced_dynamics_ui import ForcedDynamicsDialog, parse_request, forced_worker
from anvil.forced_dynamics_studies import read_forced_mode_study
from anvil.solid_qt_ui import SolidWorkbench


def check(output):
    root, path = unpack(output)
    d = ForcedDynamicsDialog(archive=path)
    errors = []
    d.error = lambda e: errors.append(str(e))
    d.show()
    Q.QApplication.processEvents()
    assert d.table.rowCount() == 8 and len(d.figure.axes) == 2
    assert d.spatial_button.isEnabled() and not d.child_button.isEnabled()
    d.node.setValue(5)
    d.table.setCurrentCell(7, 0)
    d.open_spatial()
    Q.QApplication.processEvents()
    assert d.spatial is not None and "0.0002 s" in d.spatial.notice.text()
    field = d.spatial.plotter.actors["field"].mapper.dataset
    np.testing.assert_allclose(
        field["displacement_magnitude_m"],
        np.linalg.norm(d.loaded["result"]["frames"][7]["displacement_m"], axis=1),
    )
    d.table.setCurrentCell(3, 0)
    assert d.spatial.step == 4
    d.spatial.field.setCurrentIndex(2)
    np.testing.assert_allclose(
        d.spatial.plotter.actors["field"].mapper.dataset["speed_m_s"],
        np.linalg.norm(d.loaded["result"]["frames"][3]["velocity_m_s"], axis=1),
    )
    original = d.spatial.ip_u.copy()
    d.spatial.scale.setValue(100)
    np.testing.assert_array_equal(d.spatial.ip_u, original)
    d.spatial.field.setCurrentIndex(3)
    d.spatial.element.setValue(10)
    d.spatial.gauss.setValue(4)
    assert "Native stress [Pa]" in d.spatial.probe.toPlainText()
    d.tabs.setCurrentIndex(1)
    Q.QApplication.processEvents()
    assert d.grab().save(str(output / "forced-review.png"))
    with patch.object(
        Q.QFileDialog,
        "getSaveFileName",
        return_value=(str(output / "response.csv"), ""),
    ):
        d.csv()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "time.vtu"), "")
    ):
        d.vtu()
    assert (output / "response.csv").is_file() and (output / "time.vtu").is_file()
    d.load_archive(root)
    assert (
        d.table.rowCount() == 3
        and d.child_button.isEnabled()
        and not d.vtu_button.isEnabled()
    )
    assert d.spatial is None
    d.table.setCurrentCell(2, 0)
    with patch("anvil.forced_dynamics_ui.ForcedDynamicsDialog") as child:
        d.open_child()
        child.return_value.exec.assert_called_once()
        assert (
            Path(child.call_args.kwargs["archive"])
            == root / d.loaded["report"]["records"][2]
        )
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "study.csv"), "")
    ):
        d.csv()
    with patch.object(
        Q.QFileDialog,
        "getSaveFileName",
        return_value=(str(output / "request.json"), ""),
    ):
        d.save_plan()
    before = parse_request(d.plan_text.toPlainText())
    d.plan_text.setPlainText("invalid")
    assert d.loaded is None and not d.csv_button.isEnabled()
    with patch("anvil.forced_dynamics_ui.Thread") as thread:
        d.solve()
        thread.assert_not_called()
    assert errors
    errors.clear()
    with patch.object(
        Q.QFileDialog,
        "getOpenFileName",
        return_value=(str(output / "request.json"), ""),
    ):
        d.load_plan()
    assert parse_request(d.plan_text.toPlainText()) == before
    queue = Queue()
    plan = read_forced_mode_study(root)["request"]
    with patch("anvil.forced_dynamics_ui.run_forced_mode_study", return_value=root):
        forced_worker(queue, plan, output, "selected-ccx", Event())
    value, error = queue.get_nowait()
    assert value is not None and error is None
    changed = plan.model_copy(update={"stress_relative_limit": 0.2})
    with patch("anvil.forced_dynamics_ui.run_forced_mode_study", return_value=root):
        forced_worker(queue, changed, output, "selected-ccx", Event())
    value, error = queue.get_nowait()
    assert value is None and "differs" in error
    d.thread = Mock()
    d.thread.is_alive.return_value = True
    d.reject()
    assert d.cancel.is_set() and d.isVisible()
    d.thread.is_alive.return_value = False
    w = SolidWorkbench()
    w.timer.stop()
    with patch("anvil.forced_dynamics_ui.ForcedDynamicsDialog") as opened:
        w.open_forced_dynamics_ui()
        opened.return_value.exec.assert_called_once()
        opened.reset_mock()
        w.open_forced_mode_study_ui()
        assert opened.call_args.kwargs["study"]
        w.inputs["density"].setText("7800")
        w.inputs["eigenmodes"].setText("4")
        w.geometry_dirty = False
        with patch.object(w, "active_case", return_value=plan.response.case):
            w.force_current_solid_ui()
        assert opened.call_args.kwargs["request"].density_kg_m3 == 7800
        assert opened.call_args.kwargs["request"].modes == 4
    w.close()
    d.reject()
    assert not errors


if __name__ == "__main__":
    app = Q.QApplication([])
    check(Path(sys.argv[1]))
    print("forced dynamics desktop passed", flush=True)
