"""Editable engineering data rows for installed strength and life studies."""
from PySide6 import QtCore, QtWidgets as Q


class DataTable(Q.QWidget):
    changed = QtCore.Signal()

    def __init__(self, name, defaults):
        super().__init__()
        self.name = name
        self.keys = list(defaults[0]) if isinstance(defaults[0], dict) else ["amplitude_mpa", "cycles"]
        self.table = Q.QTableWidget(0, len(self.keys))
        self.table.setHorizontalHeaderLabels([k.replace("_mpa", " [MPa]").replace("_", " ") for k in self.keys])
        self.table.itemChanged.connect(lambda _: self.changed.emit())
        self.table.setMaximumHeight(110)
        layout = Q.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        controls = Q.QHBoxLayout()
        for label, callback in (("Add row", self.add), ("Remove", self.remove)):
            button = Q.QPushButton(label)
            button.clicked.connect(callback)
            controls.addWidget(button)
        layout.addLayout(controls)
        for _ in defaults:
            self.add()

    def add(self):
        self.table.insertRow(self.table.rowCount())
        self.changed.emit()

    def remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())
            self.changed.emit()

    def values(self):
        results = []
        for i in range(self.table.rowCount()):
            row = {}
            for j, key in enumerate(self.keys):
                item = self.table.item(i, j)
                value = item.text().strip() if item else ""
                if not value and key == "f12_normalized":
                    continue
                if not value:
                    raise ValueError(f"Complete row {i+1}, {key}.")
                if key in ("name", "source", "condition", "revision"):
                    row[key] = value
                elif key == "cycles" and self.name == "blocks":
                    row[key] = int(value)
                else:
                    row[key] = float(value)
            results.append(list(row.values()) if self.name == "curve" else row)
        return results
