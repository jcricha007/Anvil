"""Qt-only review acceptance in an isolated process (also valid on Windows)."""

from pathlib import Path
import sys
from unittest.mock import patch
from PySide6 import QtWidgets as Q
from anvil.nonlinear_review import NonlinearReview
from anvil.nonlinear_review_ui import NonlinearReviewDialog, open_nonlinear_review


def run(output):
    app = Q.QApplication.instance() or Q.QApplication([])
    source = Path(__file__).parent / "fixtures/nonlinear_native/plastic"
    review = NonlinearReview(source)
    dialog = NonlinearReviewDialog(review)
    dialog.show()
    app.processEvents()
    assert dialog.increment.currentData() == 2
    assert "Load factor (pseudo-time): 1" in dialog.summary.toPlainText()
    dialog.increment.setCurrentIndex(0)
    app.processEvents()
    assert "Load factor (pseudo-time): 0.5" in dialog.summary.toPlainText()
    assert dialog.convergence.rowCount() == len(review.convergence(1))
    assert dialog.iterations.rowCount() == len(review.iterations(1))
    assert dialog.summary.isReadOnly()
    assert dialog.iterations.editTriggers() == Q.QAbstractItemView.EditTrigger.NoEditTriggers
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=""), patch.object(review, "export_csv") as export:
        dialog.export_csv()
        export.assert_not_called()
    with patch.object(Q.QFileDialog, "getSaveFileName", return_value=("", "")), patch.object(review, "export_vtu") as export:
        dialog.export_vtu()
        export.assert_not_called()
    with patch.object(Q.QFileDialog, "getSaveFileName", return_value=(str(output / "selected.vtu"), "")), patch.object(review, "export_vtu", return_value=output / "selected.vtu") as export:
        dialog.export_vtu()
        export.assert_called_once_with(str(output / "selected.vtu"), 1)
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output)), patch.object(review, "export_csv", side_effect=ValueError("tampered")), patch.object(Q.QMessageBox, "critical") as error:
        dialog.export_csv()
        assert "tampered" in error.call_args.args[2]
    # Cancellation and invalid archives never create a review or change the parent.
    parent = Q.QWidget()
    parent.setObjectName("unchanged-active-model")
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=""), patch("anvil.nonlinear_review_ui.NonlinearReview") as create:
        open_nonlinear_review(parent)
        create.assert_not_called()
    with patch.object(Q.QFileDialog, "getExistingDirectory", return_value=str(output / "missing")), patch.object(Q.QMessageBox, "critical") as error:
        open_nonlinear_review(parent)
        error.assert_called_once()
    assert parent.objectName() == "unchanged-active-model"
    dialog.reject()
    assert not dialog.isVisible()
    reopened = NonlinearReviewDialog(NonlinearReview(source))
    assert reopened.increment.currentData() == 2
    reopened.close()
    parent.close()
    print("nonlinear review dialog checks passed")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
