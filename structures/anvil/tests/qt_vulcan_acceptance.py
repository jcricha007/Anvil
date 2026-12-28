"""Opt-in actual native-archive view; no fabricated CFD/FEA results."""
from pathlib import Path
import sys
import gmsh  # Load the Windows CAD runtime before VTK/Qt DLLs.
from PySide6 import QtWidgets as Q, QtCore
from anvil.vulcan_pipeline import read_vulcan
from anvil.solid_qt_ui import SolidWorkbench

loaded = read_vulcan(Path(sys.argv[1]))
output = Path(sys.argv[2]); output.mkdir(parents=True, exist_ok=True)
app = Q.QApplication([]); window = SolidWorkbench()
window.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
window.resize(1600, 1000); window.load_review(loaded)
window.deformation.setValue(100); window.undeformed.setChecked(True)
window.boundaries.setChecked(False); window.show(); window.camera('iso')
window.plotter.camera.zoom(1.35)
app.processEvents(); window.plotter.render()
assert window.selected_region is None and not window.edges.isChecked()
assert '100x' in window.caption.text()
window.grab().save(str(output/'vulcan-stress-ui.png'))
window.plotter.screenshot(str(output/'vulcan-stress.png'))
window.cfd_pressure.setChecked(True); app.processEvents(); window.plotter.render()
window.grab().save(str(output/'vulcan-pressure-ui.png'))
window.plotter.screenshot(str(output/'vulcan-pressure.png'))
assert 'reference coordinates' in window.caption.text() and not window.deformation.isEnabled()
assert len(window.plotter.scalar_bars) == 1
window.cfd_pressure.setChecked(False)
assert window.deformation.isEnabled() and '100x' in window.caption.text()
assert window.loaded['result']['passed'] and window.loaded['transfer']['native_result_passed']
window.close(); app.processEvents()
(output/'passed.txt').write_text('Native Vulcan archive replay and Qt pressure/stress views passed.')
