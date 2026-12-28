from pathlib import Path
import sys
from unittest.mock import patch

from PySide6 import QtWidgets as Q

from anvil.composite_laminate_ui import LaminateSectionDialog

app = Q.QApplication([])
parent = Q.QWidget()
dialog = LaminateSectionDialog(parent)
source = Path(sys.argv[1])
initial = dialog.document()
with patch.object(Q.QFileDialog, 'getOpenFileName', return_value=(str(source), '')), \
     patch.object(Q.QInputDialog, 'getItem', side_effect=[('', False), ('Tab', True), ('Skin', True)]):
    dialog.import_zone()
    assert dialog.document() == initial
    dialog.import_zone()
    assert 'frame' in dialog.status.text() and dialog.document() == initial
    dialog.import_zone()
assert 'Skin' in dialog.frame_note.text()
assert all(field.text() == '' for field in dialog.loads)
dialog.calculate()
assert not dialog.result
for field, value in zip(dialog.loads, ['1000', '0', '-50', '0', '1', '0']):
    field.setText(value)
dialog.calculate()
assert dialog.result and 'Source zone ID' in dialog.results.toPlainText(), dialog.status.text()
with patch.object(Q.QFileDialog, 'getExistingDirectory', return_value=str(source.parent)):
    dialog.save_analysis()
assert dialog.archive, dialog.status.text()
other = Q.QWidget()
restored = LaminateSectionDialog(other)
with patch.object(Q.QFileDialog, 'getExistingDirectory', return_value=str(dialog.archive)):
    restored.open_analysis()
assert restored.result == dialog.result
assert restored.origin == dialog.origin
restored.close()
dialog.close()
