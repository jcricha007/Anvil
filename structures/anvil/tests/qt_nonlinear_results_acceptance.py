"""Interaction acceptance on real Qt widgets and, optionally, real VTK actors."""

from pathlib import Path
import sys
from unittest.mock import patch
import numpy as np
from PySide6 import QtCore as C, QtTest, QtWidgets as Q
from anvil.nonlinear_review import NonlinearReview
from anvil.nonlinear_review_ui import NonlinearReviewDialog


def run(output, mode):
    app = Q.QApplication.instance() or Q.QApplication([])
    source = Path(__file__).parent / "fixtures/nonlinear_native/plastic"
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    review = NonlinearReview(source)
    with patch("anvil.solid_nonlinear.solve_nonlinear", side_effect=AssertionError("Review must not solve")):
        dialog = NonlinearReviewDialog(review)
        dialog.show()
        dialog.tabs.setCurrentWidget(dialog.history)
        app.processEvents()
        history = dialog.history
        assert history.table.rowCount() == 2
        assert history.plot.selected == dialog.increment.currentData() == 2
        point = history.plot.plot_geometry()[2][0]
        QtTest.QTest.mouseClick(history.plot, C.Qt.MouseButton.LeftButton, pos=point.toPoint())
        app.processEvents()
        assert dialog.increment.currentData() == history.selected == 1
        assert "pseudo-time): 0.5" in dialog.summary.toPlainText()
        history.table.setCurrentCell(1, 0)
        assert dialog.increment.currentData() == history.plot.selected == 2
        history.displacement.setCurrentIndex(0)
        history.load.setCurrentIndex(1)
        rows = review.response_history(history.node.value())
        np.testing.assert_allclose(history.plot.x, [r["ux_m"] for r in rows])
        np.testing.assert_allclose(history.plot.y, [r["applied_fx_n"] for r in rows])
        history.node.setValue(0)
        history.load.setCurrentIndex(3)
        assert np.isfinite([p.x() for p in history.plot.plot_geometry()[2]]).all()
        history.node.setValue(review.default_history_node)
        history.displacement.setCurrentIndex(3)
        history.load.setCurrentIndex(1)
        app.processEvents()
        assert dialog.grab().save(str(output / "nonlinear-history.png"))
        if mode == "history":
            assert "pyvista" not in sys.modules
            assert "vtk" not in sys.modules
            with patch.dict(sys.modules, {"anvil.nonlinear_spatial_ui": None}), patch.object(Q.QMessageBox, "critical") as error:
                dialog.create_spatial()
                error.assert_called_once()
                assert dialog.spatial is None
                assert dialog.isVisible()
        else:
            dialog.tabs.setCurrentWidget(dialog.spatial_tab)
            dialog.create_spatial()
            app.processEvents()
            panel = dialog.spatial
            assert panel is not None
            panel.field.setCurrentIndex(4)
            panel.element.setValue(review.element_count - 1)
            panel.gauss.setValue(4)
            expected = review.spatial_data(2)
            assert f"element {review.element_count - 1}; Gauss point 4" in panel.probe.toPlainText()
            assert f"{expected['ip_von_mises_pa'][-1, -1]:.9g}" in panel.probe.toPlainText()
            probe = panel.probe.toPlainText()
            panel.scale.setValue(9)
            assert panel.probe.toPlainText() == probe
            np.testing.assert_allclose(panel.data["node_display_m"], expected["node_reference_m"] + 9 * expected["displacement_m"])
            dialog.increment.setCurrentIndex(0)
            assert panel.increment == history.selected == 1
            assert "Increment 1" in panel.probe.toPlainText()
            actor = panel.plotter.actors["field"]
            np.testing.assert_allclose(actor.mapper.dataset["ip_von_mises_pa"], review.spatial_data(1)["ip_von_mises_pa"].ravel())
            panel.field.setCurrentIndex(5)
            panel.field.setCurrentIndex(6)
            panel.field.setCurrentIndex(0)
            panel.scale.setValue(0)
            np.testing.assert_allclose(panel.plotter.actors["field"].mapper.dataset.points, expected["node_reference_m"])
            panel.fit()
        dialog.reject()
        assert not dialog.isVisible()
        if mode == "spatial":
            assert panel._closed
        reopened = NonlinearReviewDialog(NonlinearReview(source))
        assert reopened.increment.currentData() == 2
        reopened.close()
    assert before == {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    print(f"nonlinear {mode} checks passed")


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
