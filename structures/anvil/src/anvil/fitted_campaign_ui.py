"""Case factor editor for installed HELIX studies."""
import json
from math import isfinite
from pathlib import Path

from PySide6 import QtCore, QtWidgets as Q

from .beam_archives import _bytes
from .fitted_case import digest


class CaseTable(Q.QWidget):
    changed = QtCore.Signal()

    def __init__(self, review):
        super().__init__()
        self.review = review
        self.labels = review["event_labels"]
        layout = Q.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = Q.QTableWidget(0, 5+len(self.labels))
        self.table.setHorizontalHeaderLabels(["Case", "Acceleration", "Member forces",
                                               "Events", "Pressure", *self.labels])
        self.table.setToolTip("Each event column can override the Events factor. Leave it blank to inherit.")
        self.table.setMinimumHeight(126)
        self.table.setMaximumHeight(235)
        self.table.itemChanged.connect(lambda _: self.changed.emit())
        layout.addWidget(self.table)
        row = Q.QHBoxLayout()
        for name, fn in (("Add case", self.add), ("Remove", self.remove), ("Restore…", self.restore)):
            btn = Q.QPushButton(name)
            btn.clicked.connect(fn)
            row.addWidget(btn)
        layout.addLayout(row)
        self.add_case({"name": "Reference"})
        if review["uses_pressure"]:
            self.add_case({"name": "Mechanical only", "pressure": 0.})

    def add(self):
        self.add_case({"name": f"Case {self.table.rowCount()+1}"})

    def add_case(self, data):
        t = self.table
        i = t.rowCount()
        if i >= 32:
            return
        vals = [data["name"]]+[data.get(k, 1.) for k in ("acceleration", "member_forces", "events", "pressure")]
        vals += [data.get("individual_events", {}).get(str(j+1), "") for j in range(len(self.labels))]
        t.insertRow(i)
        for j, value in enumerate(vals):
            cell = Q.QTableWidgetItem(str(value))
            if j == 4 and not self.review["uses_pressure"]:
                cell.setText("0")
                cell.setFlags(QtCore.Qt.ItemIsEnabled)
            t.setItem(i, j, cell)

    def remove(self):
        if self.table.currentRow() >= 0 and self.table.rowCount() > 1:
            self.table.removeRow(self.table.currentRow())
            self.changed.emit()

    def values(self):
        rows = []
        for i in range(self.table.rowCount()):
            v = [self.table.item(i, j).text().strip() for j in range(self.table.columnCount())]
            values = list(map(float, v[1:5]))
            override = {str(j): float(value) for j, value in enumerate(v[5:], 1) if value}
            if not all(map(isfinite, [*values, *override.values()])):
                raise ValueError("Enter finite case factors.")
            rows.append(dict(name=v[0], acceleration=values[0], member_forces=values[1],
                             events=values[2], pressure=values[3], individual_events=override))
        return rows

    def restore(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, "Restore case inputs", "", "Study evidence (*.json)")
        if not path:
            return
        try:
            from .fitted_envelopes import Campaign
            record = json.loads(_bytes(Path(path), 32*1024**2))
            data = record["data"]
            if (data["study"] != "campaign" or record["sha256"] != digest(data)
                    or any(self.review[k] != data[k] for k in ("pin", "report"))):
                raise ValueError("Reopen the matching baseline first.")
            cases = Campaign.model_validate(data["inputs"]).model_dump(mode="json")["cases"]
            if any(set(map(int, c["individual_events"]))-set(range(1, len(self.labels)+1)) for c in cases):
                raise ValueError("Unknown event.")
            self.table.setRowCount(0)
            for c in cases:
                self.add_case(c)
            self.changed.emit()
        except (ValueError, OSError, TypeError, KeyError) as exc:
            Q.QMessageBox.warning(self, "Cannot restore cases", str(exc))
