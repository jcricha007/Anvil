"""Patch loads, additional clamps and free-flight selection."""
from PySide6 import QtWidgets as Q
from .solid_workspace_ui import label


def xyz(values):
    return ", ".join(map(str, values)) if values is not None else ""


def vector(text):
    return [float(v) for v in text.replace(",", " ").split()]


class LoadsPage(Q.QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        form = Q.QVBoxLayout(self)
        self.free = Q.QCheckBox("Free flight / six-axis inertia relief")
        self.free.toggled.connect(self.set_free)
        form.addWidget(self.free)
        form.addWidget(label("In free flight clear the prescribed frame acceleration to zero. "
                             "ANVIL computes linear and angular acceleration from the loads. "
                             "Gravity stays active. This static solution excludes spin and transient response."))
        self.part = Q.QComboBox()
        form.addWidget(self.part)
        self.extra = Q.QGroupBox("Additional fixed patches")
        box = Q.QVBoxLayout(self.extra)
        box.addWidget(label("Choose the first support on Study. Add further clamps here. "
                            "A blank centre and radius clamp a whole member."))
        self.supports = self.table(["Part", "XYZ [mm]", "Radius [mm]"])
        box.addWidget(self.supports)
        self.separate = Q.QCheckBox("Report each support reaction separately")
        self.separate.toggled.connect(owner.invalidate)
        box.addWidget(self.separate)
        buttons = Q.QHBoxLayout()
        buttons.addWidget(owner.button("Add clamp", lambda: self.add(self.supports, [self.part.currentText(), "", ""])))
        buttons.addWidget(owner.button("Remove clamp", lambda: self.remove(self.supports)))
        box.addLayout(buttons)
        form.addWidget(self.extra, 1)
        form.addWidget(label("Force and torque act together at the specified centre in installed axes. "
                             "Use signed XYZ values. For gear reactions use a clamp to compute the reaction "
                             "or enter an independent known force once."))
        self.kind = Q.QComboBox()
        self.kind.addItems(["Propulsion", "Gear", "Hinge", "Launch", "Recovery", "Other"])
        buttons = Q.QHBoxLayout()
        buttons.addWidget(self.kind)
        buttons.addWidget(owner.button("Add load", self.add_event))
        buttons.addWidget(owner.button("Remove load", lambda: self.remove(self.events)))
        form.addLayout(buttons)
        self.events = self.table(["Load", "Part", "XYZ [mm]", "Radius [mm]", "Force [N]", "Torque [N m]"])
        form.addWidget(self.events, 1)

    def table(self, headings):
        table = Q.QTableWidget(0, len(headings))
        table.setHorizontalHeaderLabels(headings)
        table.itemChanged.connect(self.owner.invalidate)
        return table

    def set_free(self, active):
        self.extra.setEnabled(not active)
        for control in (self.owner.clamp, self.owner.fields["centre"], self.owner.fields["radius"]):
            control.setEnabled(not active)
        self.owner.invalidate()

    def add(self, table, fields):
        if not self.part.count():
            return
        row = table.rowCount()
        table.insertRow(row)
        for j, value in enumerate(fields):
            table.setItem(row, j, Q.QTableWidgetItem(str(value)))
        table.resizeColumnsToContents()
        table.setCurrentCell(row, 0)

    def remove(self, table):
        if table.currentRow() >= 0:
            table.removeRow(table.currentRow())
            self.owner.invalidate()

    def add_event(self):
        self.add(self.events, [self.kind.currentText(), self.part.currentText(), "", "", "0, 0, 0", "0, 0, 0"])

    def populate(self, kit, case):
        self.part.clear()
        self.part.addItems([p["name"] for p in kit["parts"]])
        self.free.setChecked(bool(case and case.free_flight))
        self.separate.setChecked(bool(case and case.resolve_supports))
        self.supports.setRowCount(0)
        self.events.setRowCount(0)
        if case:
            for s in case.supports[1:]:
                self.add(self.supports, [s.part, xyz(s.centre_mm), s.radius_mm or ""])
            for e in case.events:
                self.add(self.events, [e.kind, e.part, xyz(e.centre_mm), e.radius_mm, xyz(e.force_n), xyz(e.moment_nm)])

    def settings(self, first):
        def rows(table):
            for i in range(table.rowCount()):
                yield [table.item(i, j).text().strip() for j in range(table.columnCount())]
        supports = []
        if not self.free.isChecked():
            supports.append(first)
            for part, centre, radius in rows(self.supports):
                supports.append(dict(part=part, centre_mm=vector(centre) or None, radius_mm=radius or None))
        events = [dict(kind=k, part=p, centre_mm=vector(c), radius_mm=r, force_n=vector(f), moment_nm=vector(m))
                  for k, p, c, r, f, m in rows(self.events)]
        return dict(supports=supports, free_flight=self.free.isChecked(), events=events,
                    resolve_supports=bool(supports and self.separate.isChecked()))
