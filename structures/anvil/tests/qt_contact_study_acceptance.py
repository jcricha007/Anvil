from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch, Mock
import sys
import zipfile
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.contact_studies import ContactStudy, ContactStudyReview
from anvil.contact_study_ui import ContactStudyDialog, study_worker
from anvil.contact_runs import ContactReview
from anvil.contact_ui import ContactDialog, ContactSpatialDialog
from anvil.solid_qt_ui import SolidWorkbench


def check(output):
    archive = output / "study"
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/contact_study_native/poisson.zip"
    ) as z:
        z.extractall(archive)
    dialog = ContactStudyDialog(archive=archive)
    errors = []
    dialog.error = lambda e: errors.append(str(e))
    dialog.show()
    Q.QApplication.processEvents()
    assert dialog.table.rowCount() == 6 and "criteria_met" in dialog.status.text()
    assert "Mesh criteria met: True" in dialog.detail.toPlainText()
    assert len(dialog.figure.axes) == 2
    dialog.table.selectRow(1)
    with patch("anvil.contact_ui.ContactDialog") as child:
        dialog.child()
        assert Path(child.call_args.kwargs["archive"]).is_dir()
        child.return_value.exec.assert_called_once()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "study.csv"), "")
    ):
        dialog.csv()
    assert (output / "study.csv").exists()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "plan.json"), "")
    ):
        dialog.save_plan()
    assert (
        ContactStudy.model_validate_json((output / "plan.json").read_text())
        == dialog.plan()
    )
    path = dialog.review.child("mesh", 1)
    review = ContactReview(path)
    spatial = ContactSpatialDialog(review.loaded, 9)
    spatial.show()
    for field, component in [(3, 1), (4, 2)]:
        spatial.field.setCurrentIndex(field)
        np.testing.assert_allclose(
            spatial.grid.point_data["value"],
            np.asarray(review.loaded["result"]["frames"][9]["displacement_m"])[
                :, component
            ],
        )
    assert np.max(spatial.grid.point_data["value"]) > 0
    caption = spatial.caption.text()
    spatial.scale.setValue(10)
    assert spatial.caption.text() == caption
    if Q.QApplication.platformName() != "offscreen":
        spatial.plotter.render()
        spatial.plotter.screenshot(str(output / "poisson-contact.png"))
    spatial.reject()
    setup = ContactDialog()
    setup.inputs["right_young_pa"].setText("70e9")
    setup.inputs["poisson_ratio"].setText(".3")
    assert setup.recipe().poisson_ratio == 0.3
    setup.reject()
    dialog.plan_text.setPlainText("{} invalid")
    with patch("anvil.contact_study_ui.Thread") as worker:
        dialog.solve()
        worker.assert_not_called()
    assert errors
    errors.clear()
    plan = dialog.review.loaded["request"]
    queue = Queue()
    with patch("anvil.contact_study_ui.run_contact_study", return_value=archive):
        study_worker(queue, plan, output, "selected-ccx", Event())
    value, error = queue.get_nowait()
    assert isinstance(value, ContactStudyReview) and error is None
    with patch("anvil.contact_study_ui.run_contact_study", return_value=archive):
        study_worker(
            queue,
            plan.model_copy(update={"penalty_relative_limit": 0.01}),
            output,
            "selected-ccx",
            Event(),
        )
    value, error = queue.get_nowait()
    assert value is None and "differs" in error
    dialog.thread = Mock()
    dialog.thread.is_alive.return_value = True
    dialog.reject()
    assert dialog.cancel_event.is_set() and dialog.isVisible()
    dialog.thread.is_alive.return_value = False
    workbench = SolidWorkbench()
    workbench.timer.stop()
    with patch("anvil.contact_study_ui.ContactStudyDialog") as opened:
        workbench.open_contact_study_ui()
        opened.return_value.exec.assert_called_once()
    workbench.close()
    dialog.reject()
    reopened = ContactStudyDialog(archive=archive)
    assert reopened.table.rowCount() == 6
    reopened.reject()
    assert not errors


if __name__ == "__main__":
    app = Q.QApplication([])
    check(Path(sys.argv[1]))
    print("contact study desktop passed", flush=True)
