"""Archive path and digest are literal and copyable in result dialogs."""
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
Q = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import Qt, Signal
from anvil.assembly_review_ui import AssemblyReviewDialog
from anvil.thermal_solid_review_ui import ThermalSolidReviewDialog
from anvil import nonlinear_review_ui


class HistoryStub(Q.QWidget):
    increment_selected = Signal(int)

    def __init__(self, _review):
        super().__init__()


@pytest.mark.parametrize("dialog_cls", [AssemblyReviewDialog, ThermalSolidReviewDialog,
                                         nonlinear_review_ui.NonlinearReviewDialog])
def test_archive_path_and_digest_can_be_copied_literally(dialog_cls, monkeypatch):
    app = Q.QApplication.instance() or Q.QApplication([])
    directory = "temporary/<b>North & East</b>"
    digest = "ab" * 32
    review = SimpleNamespace(directory=directory, request_sha256=digest, bodies=[], bonds=[],
                             checks={} if dialog_cls is AssemblyReviewDialog else [],
                             warnings=[], interfaces=[], boundaries=[])
    if dialog_cls is nonlinear_review_ui.NonlinearReviewDialog:
        review.increment_count = 0
        monkeypatch.setattr(nonlinear_review_ui, "NonlinearHistoryPanel", HistoryStub)
        monkeypatch.setattr(dialog_cls, "show_increment", lambda *_: None)
    dialog = dialog_cls(review)
    try:
        identity = next(label for label in dialog.findChildren(Q.QLabel) if digest in label.text())
        assert identity.textFormat() == Qt.TextFormat.PlainText
        expected = f"Archive: {directory}\nRequest SHA-256: {digest}"
        identity.setSelection(0, len(expected))
        assert identity.selectedText().splitlines() == expected.splitlines()
        flags = identity.textInteractionFlags()
        assert flags & Qt.TextInteractionFlag.TextSelectableByMouse
        assert flags & Qt.TextInteractionFlag.TextSelectableByKeyboard
    finally:
        dialog.close()
        app.processEvents()
