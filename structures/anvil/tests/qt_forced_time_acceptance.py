"""Desktop controls only; synthetic review rows do not certify native physics."""
from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch, Mock
import json
import sys
from PySide6 import QtWidgets as Q
from anvil.forced_time_studies import default_forced_time_study, ForcedTimeStudy
from anvil.forced_dynamics_ui import ForcedDynamicsDialog, parse_request, forced_worker
from anvil.solid_qt_ui import SolidWorkbench
from anvil.io import case_digest


def check(output):
    plan = default_forced_time_study()
    loaded = dict(directory=output, request=plan,
        report=dict(kind="forced_time_study_run", status="criteria_not_met", passed=False,
                    request_sha256=case_digest(plan), records=["solves/a", "solves/b", "solves/c"]),
        result=dict(rows=[dict(refinement=r, dt_s=plan.response.dt_s/r,
                  peak_sample_displacement_m=r*1e-6, peak_sample_ip_von_mises_pa=r*100.) for r in (1,2,4)],
                    changes=[{"criteria": "synthetic GUI data"}], criteria_met=False, scope="Synthetic GUI fixture; no physical acceptance."))
    loaded["result"]["changes"] = [dict(
        from_refinement=a, to_refinement=b, criteria_met=False,
        **{key: dict(error=2., allowed=1., scale=10., passed=False)
           for key in ("coincident_displacement", "coincident_stress", "peak_displacement", "peak_von_mises")}
    ) for a,b in ((1,2),(2,4))]
    d = ForcedDynamicsDialog(time_study=True)
    errors = []
    d.error = lambda e: errors.append(str(e))
    assert isinstance(parse_request(d.plan_text.toPlainText()), ForcedTimeStudy)
    d.show()
    d.display(loaded)
    Q.QApplication.processEvents()
    assert d.table.rowCount() == 3
    assert d.table.horizontalHeaderItem(0).text() == "Sample interval [s]"
    assert d.child_button.isEnabled() and not d.spatial_button.isEnabled() and not d.vtu_button.isEnabled()
    assert "criteria_not_met" in d.status.text()
    assert all(a.get_xlabel() == "Sample interval [s]" for a in d.figure.axes)
    assert d.report_button.isEnabled()
    assert "Baseline" in d.detail.toPlainText()
    d.table.setCurrentCell(1,0)
    assert "1x to 2x" in d.detail.toPlainText() and "coarse diagnostic pair" in d.detail.toPlainText()
    d.table.setCurrentCell(2,0)
    assert "2x to 4x" in d.detail.toPlainText() and "final acceptance pair" in d.detail.toPlainText()
    assert "Coincident displacement components: FAIL" in d.detail.toPlainText()
    with patch.object(Q.QFileDialog,"getSaveFileName",return_value=(str(output/"study.md"),"")), patch("anvil.forced_dynamics_ui.export_forced_time_report") as export:
        d.export_report()
        export.assert_called_once_with(output,str(output/"study.md"),expected_report=loaded["report"])
    with patch.object(Q.QFileDialog,"getSaveFileName",return_value=("","")), patch("anvil.forced_dynamics_ui.export_forced_time_report") as export:
        d.export_report()
        export.assert_not_called()
    with patch.object(Q.QFileDialog,"getSaveFileName",return_value=(str(output/"study.md"),"")), patch("anvil.forced_dynamics_ui.export_forced_time_report",side_effect=ValueError("changed since review")):
        d.export_report()
        assert errors.pop() == "changed since review"
    with patch("anvil.forced_dynamics_ui.ForcedDynamicsDialog") as child:
        d.open_child()
        assert child.call_args.kwargs["archive"] == output / "solves/c"
    with patch.object(Q.QFileDialog,"getSaveFileName",return_value=(str(output/"study.csv"),"")), patch("anvil.forced_dynamics_ui.export_forced_time_csv") as export:
        d.csv()
        export.assert_called_once_with(output,str(output/"study.csv"),expected_report=loaded["report"])
    with patch("anvil.forced_dynamics_ui._bytes",return_value=json.dumps(loaded["report"]).encode()), patch("anvil.forced_dynamics_ui.read_forced_time_study",return_value=loaded) as read:
        d.load_archive(output)
        read.assert_called_once_with(output)
    queue = Queue()
    with patch("anvil.forced_dynamics_ui.run_forced_time_study",return_value=output), patch("anvil.forced_dynamics_ui.read_forced_time_study",return_value=loaded):
        forced_worker(queue,plan,output,"ccx",Event())
    value,error=queue.get_nowait()
    assert value is loaded and error is None
    d.plan_text.setPlainText("invalid")
    assert d.loaded is None and not d.csv_button.isEnabled() and not d.report_button.isEnabled()
    with patch("anvil.forced_dynamics_ui.Thread") as thread:
        d.solve()
        thread.assert_not_called()
    assert errors
    errors.clear()
    d.thread = Mock()
    d.thread.is_alive.return_value=True
    d.reject()
    assert d.cancel.is_set() and d.isVisible()
    d.thread.is_alive.return_value=False
    w=SolidWorkbench();w.timer.stop()
    with patch("anvil.forced_dynamics_ui.ForcedDynamicsDialog") as dialog:
        w.open_forced_time_study_ui()
        assert dialog.call_args.kwargs["time_study"] is True
    w.close()
    d.display(loaded)
    Q.QApplication.processEvents()
    d.table.setCurrentCell(2,0)
    Q.QApplication.processEvents()
    assert d.grab().save(str(output/"time-study-controls.png"))
    d.reject()
    assert not errors

if __name__ == "__main__":
    app=Q.QApplication([])
    check(Path(sys.argv[1]))
    print("forced time desktop passed",flush=True)
