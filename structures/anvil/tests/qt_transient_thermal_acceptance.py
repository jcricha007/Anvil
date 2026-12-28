from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch, Mock
import sys
import numpy as np
from PySide6 import QtWidgets as Q
from test_transient_thermal_archives import unpack
from anvil.transient_thermal_ui import (
    TransientThermalDialog,
    parse_request,
    transient_worker,
)
from anvil.transient_thermal_studies import read_timestep_study
from anvil.solid_qt_ui import SolidWorkbench


def check(output):
    root, path = unpack(output)
    d = TransientThermalDialog(archive=path)
    errors = []
    d.error = lambda e: errors.append(str(e))
    d.show()
    Q.QApplication.processEvents()
    assert d.table.rowCount() == 2 and len(d.figure.axes) == 2
    assert d.spatial_button.isEnabled() and not d.child_button.isEnabled()
    d.table.setCurrentCell(1, 0)
    assert "10 s" in d.time_label.text()
    d.open_spatial()
    Q.QApplication.processEvents()
    assert d.spatial is not None
    np.testing.assert_allclose(
        d.spatial.plotter.actors["field"].mapper.dataset["temperature_k"],
        d.review.steps[1]["temperature_k"],
    )
    d.table.setCurrentCell(0, 0)
    assert d.spatial.review.time_s == 5
    np.testing.assert_allclose(
        d.spatial.data["temperature_k"], d.review.steps[0]["temperature_k"]
    )
    d.spatial.field.setCurrentIndex(2)
    d.spatial.interface.setCurrentIndex(1)
    assert "interface" in d.spatial.plotter.actors
    d.spatial.element.setValue(d.spatial.review.element_count - 1)
    d.spatial.gauss.setValue(4)
    assert "Recovered heat flux" in d.spatial.probe.toPlainText()
    d.tabs.setCurrentIndex(1)
    Q.QApplication.processEvents()
    assert d.grab().save(str(output / "transient-review.png"))
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "history.csv"), "")
    ):
        d.csv()
    assert (output / "history.csv").is_file()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "time.vtu"), "")
    ):
        d.vtu()
    assert (output / "time.vtu").is_file()
    d.load_archive(root)
    assert (
        d.table.rowCount() == 3
        and d.child_button.isEnabled()
        and not d.vtu_button.isEnabled()
    )
    assert d.spatial is None and "criteria_met" in d.status.text()
    d.table.setCurrentCell(2, 0)
    with patch("anvil.transient_thermal_ui.TransientThermalDialog") as child:
        d.open_child()
        child.return_value.exec.assert_called_once()
        assert Path(child.call_args.kwargs["archive"]) == (
            root / d.study["report"]["records"][2]
        )
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "study.csv"), "")
    ):
        d.csv()
    assert (output / "study.csv").is_file()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "plan.json"), "")
    ):
        d.save_plan()
    before = parse_request(d.plan_text.toPlainText())
    d.plan_text.setPlainText("bad input")
    with patch("anvil.transient_thermal_ui.Thread") as thread:
        d.solve()
        thread.assert_not_called()
    assert errors
    errors.clear()
    with patch.object(
        Q.QFileDialog, "getOpenFileName", return_value=(str(output / "plan.json"), "")
    ):
        d.load_plan()
    assert parse_request(d.plan_text.toPlainText()) == before
    queue = Queue()
    plan = read_timestep_study(root)["request"]
    with patch("anvil.transient_thermal_ui.run_timestep_study", return_value=root):
        transient_worker(queue, plan, output, "selected-elmer", Event())
    value, error = queue.get_nowait()
    assert value is not None and error is None
    changed = plan.model_copy(update={"temperature_limit_k": 0.2})
    with patch("anvil.transient_thermal_ui.run_timestep_study", return_value=root):
        transient_worker(queue, changed, output, "selected-elmer", Event())
    value, error = queue.get_nowait()
    assert value is None and "differs" in error
    d.thread = Mock()
    d.thread.is_alive.return_value = True
    d.reject()
    assert d.cancel.is_set() and d.isVisible()
    d.thread.is_alive.return_value = False
    w = SolidWorkbench()
    w.timer.stop()
    with patch("anvil.transient_thermal_ui.TransientThermalDialog") as opened:
        w.open_transient_thermal_ui()
        opened.return_value.exec.assert_called_once()
        opened.reset_mock()
        w.open_thermal_timestep_ui()
        assert opened.call_args.kwargs["study"]
    w.close()
    d.reject()
    reopened = TransientThermalDialog(archive=path)
    assert reopened.table.rowCount() == 2
    reopened.reject()
    assert not errors


if __name__ == "__main__":
    app = Q.QApplication([])
    check(Path(sys.argv[1]))
    print("transient thermal desktop passed", flush=True)
