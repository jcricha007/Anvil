"""Exercise actual Qt dialog dismissal with a renderer spy, no geometry/solve."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from unittest.mock import Mock
import pytest

Q = pytest.importorskip('PySide6.QtWidgets')
from PySide6 import QtCore, QtTest
pytest.importorskip('pyvistaqt')
from anvil.structural_spatial_ui import DisplacementSpatialWindow


@pytest.mark.parametrize('dismiss', ['reject', 'accept', 'done', 'close', 'escape'])
def test_all_dismissal_paths_release_renderer_once(dismiss):
    app = Q.QApplication.instance() or Q.QApplication([])
    # Real dialog event dispatch; construction of engineering data/VTK excluded.
    window = DisplacementSpatialWindow.__new__(DisplacementSpatialWindow)
    Q.QDialog.__init__(window)
    window._closed = False
    window.plotter = Mock()
    window.show()
    app.processEvents()
    if dismiss == 'escape':
        QtTest.QTest.keyClick(window, QtCore.Qt.Key_Escape)
    elif dismiss == 'done':
        window.done(Q.QDialog.Rejected)
    else:
        getattr(window, dismiss)()
    app.processEvents()
    assert not window.isVisible()
    window.plotter.close.assert_called_once_with()
    window.reject()
    window.plotter.close.assert_called_once_with()
    window.deleteLater()
    app.processEvents()
