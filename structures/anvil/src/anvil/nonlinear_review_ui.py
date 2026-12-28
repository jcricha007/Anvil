"""Read-only nonlinear archive dialog; Qt is optional outside the desktop."""

from PySide6 import QtWidgets as Q
from .archive_identity_ui import archive_identity_label
from .nonlinear_review import NonlinearReview
from .nonlinear_history_ui import NonlinearHistoryPanel


class NonlinearReviewDialog(Q.QDialog):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review = review
        self.setWindowTitle("ANVIL | Checked nonlinear archive review")
        self.resize(1100, 850)
        self.spatial = None
        layout = Q.QVBoxLayout(self)
        layout.addWidget(archive_identity_label(review.directory, review.request_sha256))
        notice = Q.QLabel(
            "Read-only archive snapshot; the active model is unchanged. "
            "Load factor is pseudo-time, NOT physical time. "
            "Stress peaks are unaveraged integration-point Cauchy stress, NOT nodal stress."
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.increment = Q.QComboBox()
        for number in range(1, review.increment_count + 1):
            row = review.summary(number)
            self.increment.addItem(
                f"Increment {row['increment']} | load factor {row['load_factor']:.7g}", number
            )
        layout.addWidget(self.increment)
        self.tabs = tabs = Q.QTabWidget()
        layout.addWidget(tabs, 1)
        self.summary = Q.QPlainTextEdit()
        self.summary.setReadOnly(True)
        tabs.addTab(self.summary, "SI summary and checks")
        self.history = NonlinearHistoryPanel(review)
        tabs.addTab(self.history, "Response history")
        self.spatial_tab = Q.QWidget()
        self.spatial_layout = Q.QVBoxLayout(self.spatial_tab)
        self.open_spatial = Q.QPushButton("Open 3D increment view")
        self.open_spatial.clicked.connect(self.create_spatial)
        self.spatial_layout.addWidget(self.open_spatial)
        self.spatial_note = Q.QLabel("Requires the workbench3d extra. Archive summaries and histories also work without VTK.")
        self.spatial_note.setWordWrap(True)
        self.spatial_layout.addWidget(self.spatial_note)
        self.spatial_layout.addStretch()
        tabs.addTab(self.spatial_tab, "Spatial results")
        self.convergence = Q.QTableWidget()
        self.iterations = Q.QTableWidget()
        tabs.addTab(self.convergence, "Native attempts / cutbacks")
        tabs.addTab(self.iterations, "Native iteration diagnostics")
        warning = Q.QPlainTextEdit("\n".join(review.warnings))
        warning.setReadOnly(True)
        tabs.addTab(warning, "Scope and limitations")
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        for title, callback in [
            ("Export all increments CSV", self.export_csv),
            ("Export selected increment VTU", self.export_vtu),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(title)
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.status = Q.QLabel("Archive reproduced from native output; no solver executed by this review.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.increment.currentIndexChanged.connect(self.show_increment)
        self.history.increment_selected.connect(lambda number: self.increment.setCurrentIndex(number - 1))
        self.increment.setCurrentIndex(review.increment_count - 1)
        self.show_increment()

    @staticmethod
    def populate(table, rows, columns):
        table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSortingEnabled(False)
        table.setColumnCount(len(columns))
        table.setHorizontalHeaderLabels([title for _, title in columns])
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, (key, _) in enumerate(columns):
                value = row[key]
                text = f"{value:.7g}" if isinstance(value, float) else str(value)
                table.setItem(i, j, Q.QTableWidgetItem(text))
        table.resizeColumnsToContents()

    def show_increment(self, *_):
        number = self.increment.currentData()
        self.history.set_increment(number)
        if self.spatial is not None:
            self.spatial.set_increment(number)
        row = self.review.summary(number)
        labels = [
            ("increment", "Accepted increment"), ("load_factor", "Load factor (pseudo-time)"),
            ("attempt", "Accepted attempt"), ("iterations", "Iterations in accepted attempt"),
            ("max_displacement_m", "Maximum displacement magnitude [m]"),
            ("max_ip_von_mises_pa", "Maximum unaveraged IP von Mises [Pa]"),
            ("max_equivalent_plastic_strain", "Maximum equivalent plastic strain [dimensionless]"),
            ("minimum_deformation_jacobian", "Minimum deformation Jacobian [dimensionless]"),
        ]
        self.summary.setPlainText("\n".join(f"{label}: {row[key]:.9g}" for key, label in labels)
            + "\n\nIndependent equilibrium checks (relative; not accuracy / stability certification):\n"
            + "\n".join(f"{key}: {value:.9g}" for key, value in row["checks"].items()))
        self.populate(self.convergence, self.review.convergence(number), [
            ("attempt", "Attempt"), ("converged", "Accepted"), ("iterations", "Iterations"),
            ("load_factor", "Load factor (pseudo-time)"), ("increment_size", "Increment size"),
        ])
        self.populate(self.iterations, self.review.iterations(number), [
            ("attempt", "Attempt"), ("iteration", "Iteration"),
            ("force_residual_percent", "Native force residual [%]"),
            ("displacement_correction_percent", "Native displacement correction [%]"),
        ])

    def create_spatial(self):
        if self.spatial is not None:
            return
        try:
            from .nonlinear_spatial_ui import NonlinearSpatialPanel

            panel = NonlinearSpatialPanel(self.review, self.increment.currentData(), self.spatial_tab)
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL spatial review unavailable", str(exc))
            return
        self.spatial = panel
        self.open_spatial.hide()
        self.spatial_note.hide()
        self.spatial_layout.takeAt(2)  # Remove the placeholder stretch.
        self.spatial_layout.addWidget(panel, 1)

    def done(self, result):
        if self.spatial is not None:
            self.spatial.close()
        super().done(result)

    def export_csv(self):
        path = Q.QFileDialog.getExistingDirectory(self, "CSV export outside immutable archive")
        if not path:
            return
        try:
            self.status.setText(str(self.review.export_csv(path)))
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL export refused", str(exc))

    def export_vtu(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "VTU export outside immutable archive", "nonlinear-increment.vtu", "VTU (*.vtu)"
        )
        if not path:
            return
        try:
            self.status.setText(str(self.review.export_vtu(path, self.increment.currentData())))
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL export refused", str(exc))


def open_nonlinear_review(parent):
    path = Q.QFileDialog.getExistingDirectory(parent, "Open checked nonlinear archive")
    if not path:
        return
    try:
        review = NonlinearReview(path)
        NonlinearReviewDialog(review, parent).exec()
    except Exception as exc:
        Q.QMessageBox.critical(parent, "ANVIL nonlinear review refused", str(exc))


def main(argv=None):
    """Open a checked archive without loading or replacing an editable model."""
    import argparse

    parser = argparse.ArgumentParser(description="ANVIL checked nonlinear archive review")
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    review = NonlinearReview(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = NonlinearReviewDialog(review)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
