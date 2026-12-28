"""Read-only sensitivity review; child fields use the existing nonlinear dialog."""

from PySide6 import QtWidgets as Q
from .nonlinear_history_ui import ResponsePlot
from .nonlinear_study_archives import checked_study_snapshot, export_nonlinear_study_csv, read_nonlinear_study


class NonlinearStudyDialog(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent)
        self.loaded = loaded
        self.setWindowTitle("ANVIL | Checked nonlinear sensitivity study")
        self.resize(1150, 820)
        layout = Q.QVBoxLayout(self)
        identity = Q.QLabel(f"Study: {loaded['directory']}\nRequest SHA-256: {loaded['report']['request_sha256']}")
        identity.setWordWrap(True)
        layout.addWidget(identity)
        self.status = Q.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.series = Q.QComboBox()
        self.series.addItem("Mesh refinement — finest increment cap held fixed", "mesh")
        self.series.addItem("Load-increment refinement — finest mesh held fixed", "increment")
        layout.addWidget(self.series)
        self.plot = ResponsePlot()
        self.plot.setToolTip("Click a sample to select its study level. Exact values are in the table.")
        layout.addWidget(self.plot, 2)
        self.table = Q.QTableWidget()
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(Q.QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(self.table, 1)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(135)
        layout.addWidget(self.detail)
        warning = Q.QLabel("\n".join(loaded["results"]["warnings"][:3]))
        warning.setWordWrap(True)
        layout.addWidget(warning)
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        for title, slot in [("Review selected child run", self.open_child),
                            ("Export checked study CSV", self.export_csv), ("Close", self.reject)]:
            button = Q.QPushButton(title)
            button.clicked.connect(slot)
            actions.addWidget(button)
        self.series.currentIndexChanged.connect(self.show_series)
        self.table.currentCellChanged.connect(self.select_row)
        self.plot.increment_selected.connect(lambda level: self.table.setCurrentCell(level - 1, 0))
        self.show_series()

    def show_series(self, *_):
        kind = self.series.currentData()
        series = self.loaded["results"][kind]
        self.rows = series["levels"]
        overall = "met" if self.loaded["results"]["criteria_met"] else "not met"
        selected = "met" if series["criteria_met"] else "not met"
        self.status.setText(f"Native solves completed and replayed. Overall sensitivity criteria: {overall}. "
                            f"Selected series criteria: {selected}. Monitor: signed load-weighted end displacement at full load.")
        columns = [("level", "Level"), ("mesh_size_m", "Mesh size [m]"), ("elements", "Elements"),
                   ("increment_cap", "Requested cap"), ("maximum_accepted_increment", "Max accepted increment"),
                   ("accepted_increments", "Accepted increments"), ("end_displacement_m", "End U [m]"),
                   ("change_relative", "Relative change"), ("within_tolerance", "Within tolerance"),
                   ("resolution_increased", "Resolution increased")]
        self.table.blockSignals(True)
        try:
            self.table.setColumnCount(len(columns))
            self.table.setHorizontalHeaderLabels([title for _, title in columns])
            self.table.setRowCount(len(self.rows))
            for i, row in enumerate(self.rows):
                for j, (key, _) in enumerate(columns):
                    value = row[key]
                    text = "—" if value is None else f"{value:.7g}" if isinstance(value, float) else str(value)
                    self.table.setItem(i, j, Q.QTableWidgetItem(text))
            self.table.resizeColumnsToContents()
            self.table.setCurrentCell(len(self.rows) - 1, 0)
        finally:
            self.table.blockSignals(False)
        self.select_row(len(self.rows) - 1)

    def select_row(self, row, *_):
        if not 0 <= row < len(self.rows):
            return
        kind = self.series.currentData()
        key = "mesh_size_m" if kind == "mesh" else "maximum_accepted_increment"
        self.plot.set_series([r[key] for r in self.rows], [r["end_displacement_m"] for r in self.rows],
                             "Mesh size [m]" if kind == "mesh" else "Maximum accepted load increment",
                             "Signed load-weighted end displacement [m]", row + 1)
        sample = self.rows[row]
        self.detail.setPlainText("\n".join(f"{key}: {sample[key]}" for key in (
            "run_directory", "change_absolute_m", "change_limit_m", "max_ip_von_mises_pa",
            "max_equivalent_plastic_strain", "minimum_deformation_jacobian", "cutback_attempts")))

    def open_child(self):
        from .nonlinear_review import NonlinearReview
        from .nonlinear_review_ui import NonlinearReviewDialog

        row = self.table.currentRow()
        if row < 0:
            return
        try:
            checked = checked_study_snapshot(self.loaded["directory"], self.loaded["report"])
            sample = checked["results"][self.series.currentData()]["levels"][row]
            review = NonlinearReview(checked["directory"] / sample["run_directory"])
            if review.request_sha256 != sample["request_sha256"]:
                raise ValueError("Selected study child changed; reopen the study.")
            NonlinearReviewDialog(review, self).exec()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL study child refused", str(exc))

    def export_csv(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Study CSV outside immutable archive")
        if not path:
            return
        try:
            output = export_nonlinear_study_csv(self.loaded["directory"], path, expected_report=self.loaded["report"])
            self.status.setText(f"Checked CSV exported to {output}")
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL study export refused", str(exc))


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Review a checked nonlinear sensitivity study")
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    loaded = read_nonlinear_study(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = NonlinearStudyDialog(loaded)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
