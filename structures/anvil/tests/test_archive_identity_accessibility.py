import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from anvil.archive_identity_ui import archive_identity_label


def test_archive_identity_exposes_literal_path_and_digest_to_accessibility_clients():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    label = archive_identity_label("A & B/échantillon", "ab" * 32)
    assert label.accessibleName() == "Archive identity"
    assert label.accessibleDescription() == label.text()
    assert "A & B/échantillon" in label.accessibleDescription()
    label.deleteLater()
    app.processEvents()
