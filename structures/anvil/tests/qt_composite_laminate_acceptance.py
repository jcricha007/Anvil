"""Real Qt editor: calculation, stale result clearing and invalid draft retention."""
import json
from pathlib import Path
import sys

from PySide6 import QtWidgets as Q
from anvil.composite_laminate_ui import LaminateSectionDialog

app = Q.QApplication([])
parent = Q.QWidget()
parent.case = object(); active = parent.case
dialog = LaminateSectionDialog(parent)
dialog.calculate()
assert dialog.result and dialog.result['passed'], dialog.status.text()
assert 'Ply-face local stresses' in dialog.results.toPlainText()
dialog.loads[0].setText('20000')
assert dialog.result is None and not dialog.results.toPlainText()
dialog.calculate(); assert dialog.result
dialog.plies.selectRow(0); dialog.move_ply(1)
assert dialog.plies.item(0, 1).text() == '45.0'
assert dialog.result is None
dialog.materials.item(0, 2).setText('1e-')
assert 'Incomplete' in dialog.status.text()
saved = json.loads(json.dumps(parent._anvil_tool_documents))
dialog.close()
other = Q.QWidget(); other._anvil_tool_documents = saved
reopened = LaminateSectionDialog(other)
assert reopened.materials.item(0, 2).text() == '1e-'
reopened.calculate(); assert reopened.result is None
reopened.materials.item(0, 2).setText('135')
reopened.calculate(); assert reopened.result
assert parent.case is active
reopened.show(); app.processEvents()
reopened.grab().save(str(Path(sys.argv[1])/'laminate-editor.png'))
reopened.close(); parent.close(); other.close(); app.processEvents()
(Path(sys.argv[1])/'laminate-ui-passed.txt').write_text('passed')
