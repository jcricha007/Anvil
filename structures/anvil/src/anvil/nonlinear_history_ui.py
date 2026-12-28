"""Qt-only response history; no plotting, viewer or solver dependency."""

import numpy as np
from PySide6 import QtCore as C, QtGui as G, QtWidgets as Q


class ResponsePlot(Q.QWidget):
    increment_selected = C.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 260)
        self.x = self.y = np.array([])
        self.selected = 1
        self.x_label = self.y_label = ""
        self.setToolTip("Click a sample to select its accepted increment.")

    def set_series(self, x, y, x_label, y_label, selected):
        self.x, self.y = np.array(x, float), np.array(y, float)
        self.x_label, self.y_label, self.selected = x_label, y_label, selected
        self.update()

    def plot_geometry(self):
        rect = C.QRectF(105, 40, max(1, self.width() - 140), max(1, self.height() - 100))
        limits = []
        for values in (self.x, self.y):
            lo, hi = float(values.min()), float(values.max())
            span = hi - lo
            # Do not turn roundoff in a nearly constant physical quantity into
            # a full-height trend. Exact samples remain available in the table.
            pad = max(span * 0.08, max(abs(lo), abs(hi)) * 0.001, 1e-12)
            limits.append((lo - pad, hi + pad))
        (xmin, xmax), (ymin, ymax) = limits
        points = [C.QPointF(rect.left() + (x - xmin) / (xmax - xmin) * rect.width(),
                            rect.bottom() - (y - ymin) / (ymax - ymin) * rect.height())
                  for x, y in zip(self.x, self.y)]
        return rect, limits, points

    def paintEvent(self, event):
        painter = G.QPainter(self)
        painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), G.QColor("#10212c"))
        if not len(self.x):
            return
        rect, limits, points = self.plot_geometry()
        painter.setPen(G.QColor("#dbe7ed"))
        painter.drawText(C.QRectF(10, 8, self.width() - 20, 25),
                         C.Qt.AlignmentFlag.AlignCenter, self.y_label)
        painter.drawText(C.QRectF(80, self.height() - 30, self.width() - 100, 25),
                         C.Qt.AlignmentFlag.AlignCenter, self.x_label)
        for tick in range(5):
            fraction = tick / 4
            x = rect.left() + fraction * rect.width()
            y = rect.bottom() - fraction * rect.height()
            painter.setPen(G.QColor("#334955"))
            painter.drawLine(C.QPointF(x, rect.top()), C.QPointF(x, rect.bottom()))
            painter.drawLine(C.QPointF(rect.left(), y), C.QPointF(rect.right(), y))
            painter.setPen(G.QColor("#dbe7ed"))
            xv = limits[0][0] + fraction * (limits[0][1] - limits[0][0])
            yv = limits[1][0] + fraction * (limits[1][1] - limits[1][0])
            painter.drawText(C.QRectF(x - 45, rect.bottom() + 4, 90, 20),
                             C.Qt.AlignmentFlag.AlignCenter, f"{xv:.6g}")
            painter.drawText(C.QRectF(4, y - 10, 92, 20),
                             C.Qt.AlignmentFlag.AlignRight | C.Qt.AlignmentFlag.AlignVCenter, f"{yv:.6g}")
        painter.setPen(G.QPen(G.QColor("#58c4df"), 2))
        painter.drawPolyline(G.QPolygonF(points))
        for i, point in enumerate(points, 1):
            painter.setBrush(G.QColor("#ffb45b" if i == self.selected else "#58c4df"))
            painter.drawEllipse(point, 6 if i == self.selected else 4, 6 if i == self.selected else 4)

    def mousePressEvent(self, event):
        if event.button() == C.Qt.MouseButton.LeftButton and len(self.x):
            points = self.plot_geometry()[2]
            distances = [(p.x() - event.position().x()) ** 2 + (p.y() - event.position().y()) ** 2 for p in points]
            closest = int(np.argmin(distances))
            if distances[closest] <= 16 ** 2:
                self.increment_selected.emit(closest + 1)
        super().mousePressEvent(event)


class NonlinearHistoryPanel(Q.QWidget):
    increment_selected = C.Signal(int)

    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review, self.selected = review, review.increment_count
        layout = Q.QVBoxLayout(self)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(Q.QLabel("Node (zero-based)"))
        self.node = Q.QSpinBox()
        self.node.setRange(0, review.node_count - 1)
        self.node.setValue(review.default_history_node)
        controls.addWidget(self.node)
        self.displacement = Q.QComboBox()
        for label, key in [("Ux [m]", "ux_m"), ("Uy [m]", "uy_m"), ("Uz [m]", "uz_m"),
                           ("Displacement magnitude [m]", "displacement_magnitude_m")]:
            self.displacement.addItem(label, key)
        self.displacement.setCurrentIndex(3)
        controls.addWidget(self.displacement)
        self.load = Q.QComboBox()
        self.load.addItem("Load factor (pseudo-time)", "load_factor")
        for axis in "xyz":
            self.load.addItem(f"Whole-model applied F{axis} [N]", f"applied_f{axis}_n")
        controls.addWidget(self.load)
        notice = Q.QLabel(
            "Accepted increments only; no synthetic origin or failed attempts. Lines connect samples. "
            "Applied force is the resultant over the whole model, not a force at the selected node. "
            "Click a plot sample or table row to select an increment."
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.plot = ResponsePlot()
        layout.addWidget(self.plot, 2)
        self.table = Q.QTableWidget()
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(Q.QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table, 1)
        self.columns = [("increment", "Increment"), ("load_factor", "Load factor"),
                        ("ux_m", "Ux [m]"), ("uy_m", "Uy [m]"), ("uz_m", "Uz [m]"),
                        ("displacement_magnitude_m", "|U| [m]"),
                        ("applied_fx_n", "Total Fx [N]"), ("applied_fy_n", "Total Fy [N]"),
                        ("applied_fz_n", "Total Fz [N]")]
        self.table.setColumnCount(len(self.columns))
        self.table.setHorizontalHeaderLabels([label for _, label in self.columns])
        self.node.valueChanged.connect(self.refresh)
        self.displacement.currentIndexChanged.connect(self.refresh)
        self.load.currentIndexChanged.connect(self.refresh)
        self.plot.increment_selected.connect(self.increment_selected.emit)
        self.table.currentCellChanged.connect(self.select_row)
        self.refresh()

    def select_row(self, row, *_):
        if row >= 0:
            self.increment_selected.emit(row + 1)

    def refresh(self, *_):
        self.rows = self.review.response_history(self.node.value())
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self.rows))
            for i, row in enumerate(self.rows):
                for j, (key, _) in enumerate(self.columns):
                    self.table.setItem(i, j, Q.QTableWidgetItem(f"{row[key]:.9g}"))
            self.table.resizeColumnsToContents()
        finally:
            self.table.blockSignals(False)
        self.set_increment(self.selected)

    def set_increment(self, increment):
        self.selected = increment
        self.plot.set_series(
            [row[self.displacement.currentData()] for row in self.rows],
            [row[self.load.currentData()] for row in self.rows],
            f"Node {self.node.value()} — {self.displacement.currentText()}",
            self.load.currentText(), increment,
        )
        self.table.blockSignals(True)
        try:
            self.table.selectRow(increment - 1)
        finally:
            self.table.blockSignals(False)
