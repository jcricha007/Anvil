"""Exercise real setup, history, export and spatial controls against native evidence."""

from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import patch
import sys
import zipfile
import numpy as np
from PySide6 import QtWidgets as Q
from anvil.contact_ui import ContactDialog, ContactSpatialDialog, contact_worker
from anvil.contact_runs import ContactReview
from anvil.solid_qt_ui import SolidWorkbench


def check(output):
    archive = output / "archive"
    archive.mkdir()
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/contact_native/closure_release.zip"
    ) as z:
        z.extractall(archive)
    dialog = ContactDialog(archive=archive)
    errors = []
    dialog.error = lambda e: errors.append(str(e))
    dialog.show()
    Q.QApplication.processEvents()
    assert (
        dialog.table.rowCount() >= 20
        and "Check utilization" in dialog.detail.toPlainText()
    )
    dialog.table.selectRow(dialog.table.rowCount() - 1)
    assert "| open |" in dialog.detail.toPlainText()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "cycle.csv"), "")
    ):
        dialog.csv()
    assert (output / "cycle.csv").is_file()
    with patch.object(
        Q.QFileDialog, "getSaveFileName", return_value=(str(output / "last.vtu"), "")
    ):
        dialog.vtu()
    assert (output / "last.vtu").is_file()
    spatial = ContactSpatialDialog(dialog.review.loaded, 9)
    spatial.show()
    Q.QApplication.processEvents()
    spatial.field.setCurrentIndex(2)
    assert np.max(spatial.surface.cell_data["pressure_pa"]) > 6e6
    spatial.scale.setValue(5)
    x, _ = dialog.review.loaded["request"].arrays()
    u = np.asarray(dialog.review.loaded["result"]["frames"][9]["displacement_m"])
    np.testing.assert_allclose(spatial.grid.points, x + 5 * u)
    spatial.frame.setCurrentIndex(spatial.frame.count() - 1)
    assert np.max(spatial.surface.cell_data["pressure_pa"]) == 0
    spatial.field.setCurrentIndex(1)
    assert "Signed gap" not in spatial.caption.text()
    if Q.QApplication.platformName() != "offscreen":
        spatial.plotter.render()
        spatial.plotter.screenshot(str(output / "contact-spatial.png"))
    spatial.reject()
    dialog.inputs["poisson_ratio"].setText("0.3")
    with patch("anvil.contact_ui.Thread") as thread:
        dialog.solve()
        thread.assert_not_called()
    assert errors
    errors.clear()
    dialog.inputs["poisson_ratio"].setText("0")
    queue = Queue()
    r = dialog.review.loaded["request"]
    with (
        patch("anvil.contact_ui.prepare_contact", return_value=r),
        patch("anvil.contact_ui.solve_contact", return_value=archive),
    ):
        contact_worker(queue, r.recipe, output, "selected-ccx", Event())
    value, error = queue.get_nowait()
    assert isinstance(value, ContactReview) and error is None
    other = r.recipe.model_copy(update={"initial_gap_m": 2e-5})
    with (
        patch("anvil.contact_ui.prepare_contact", return_value=r),
        patch("anvil.contact_ui.solve_contact", return_value=archive),
    ):
        contact_worker(queue, other, output, "selected-ccx", Event())
    value, error = queue.get_nowait()
    assert value is None and "differs" in error
    workbench = SolidWorkbench()
    workbench.timer.stop()
    with patch("anvil.contact_ui.ContactDialog") as opened:
        workbench.open_contact_ui()
        opened.return_value.exec.assert_called_once()
    workbench.close()
    dialog.reject()
    assert not errors


if __name__ == "__main__":
    app = Q.QApplication([])
    check(Path(sys.argv[1]))
    print("contact desktop passed", flush=True)
