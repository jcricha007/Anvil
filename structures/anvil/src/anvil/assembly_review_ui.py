"""Read-only checked bonded-body results; VTK is optional until requested."""

from PySide6 import QtWidgets as Q
from .archive_identity_ui import archive_identity_label
from .assembly_review import AssemblyReview


def populate(table, rows, columns):
    table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(Q.QAbstractItemView.SelectionMode.SingleSelection)
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels([label for _, label in columns])
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, (key, _) in enumerate(columns):
            value = row[key]
            text = f"{value:.7g}" if isinstance(value, float) else str(value)
            table.setItem(i, j, Q.QTableWidgetItem(text))
    table.resizeColumnsToContents()


class AssemblyReviewDialog(Q.QDialog):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review, self.spatial = review, None
        self.setWindowTitle("ANVIL | Checked bonded assembly")
        self.resize(1150, 800)
        layout = Q.QVBoxLayout(self)
        layout.addWidget(archive_identity_label(review.directory, review.request_sha256))
        notice = Q.QLabel("Linear elastic bodies with conforming perfect bonds. Select a body or bond to inspect its forces. "
                          "Stress values are unaveraged integration-point results. Units: metres, newtons, pascals, joules.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.tabs = tabs = Q.QTabWidget()
        layout.addWidget(tabs, 1)
        page = Q.QWidget()
        body_layout = Q.QVBoxLayout(page)
        self.bodies = Q.QTableWidget()
        rows = [dict(b, material_name=b["material"]["name"], young=b["material"]["young_modulus_pa"],
                     poisson=b["material"]["poisson_ratio"]) for b in review.bodies]
        populate(self.bodies, rows, [("name", "Body"), ("material_name", "Material"),
                 ("young", "Young's modulus [Pa]"), ("poisson", "Poisson ratio"),
                 ("elements", "Elements"), ("max_displacement_m", "Max |U| [m]"),
                 ("max_ip_von_mises_pa", "Max IP von Mises [Pa]"), ("strain_energy_j", "Energy [J]")])
        body_layout.addWidget(self.bodies, 1)
        self.body_detail = Q.QPlainTextEdit()
        self.body_detail.setReadOnly(True)
        body_layout.addWidget(self.body_detail)
        tabs.addTab(page, "Bodies and materials")
        page = Q.QWidget()
        bond_layout = Q.QVBoxLayout(page)
        self.bonds = Q.QTableWidget()
        populate(self.bonds, review.bonds, [("name", "Bond"), ("body_a", "Body A"), ("body_b", "Body B"),
                 ("face_count", "Shared faces"), ("action_reaction_relative", "Action / reaction residual")])
        bond_layout.addWidget(self.bonds, 1)
        self.bond_detail = Q.QPlainTextEdit()
        self.bond_detail.setReadOnly(True)
        bond_layout.addWidget(self.bond_detail)
        tabs.addTab(page, "Bond force transfer")
        self.spatial_tab = Q.QWidget()
        self.spatial_layout = Q.QVBoxLayout(self.spatial_tab)
        self.open_spatial = Q.QPushButton("Open 3D assembly view")
        self.open_spatial.clicked.connect(self.create_spatial)
        self.spatial_layout.addWidget(self.open_spatial)
        self.spatial_layout.addStretch()
        tabs.addTab(self.spatial_tab, "Spatial results")
        checks = Q.QPlainTextEdit("Physical consistency checks, relative residuals (limit 0.0002):\n\n"
            + "\n".join(f"{key}: {value:.9g}" for key, value in review.checks.items()))
        checks.setReadOnly(True)
        tabs.addTab(checks, "Checks")
        scope = Q.QPlainTextEdit("\n\n".join(review.warnings))
        scope.setReadOnly(True)
        tabs.addTab(scope, "Scope")
        buttons = Q.QHBoxLayout()
        layout.addLayout(buttons)
        for label, callback in [("Export CSV", self.export_csv), ("Export VTU", self.export_vtu), ("Close", self.reject)]:
            button = Q.QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        self.status = Q.QLabel("Physical checks passed and reproduced from native output. Read-only review.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.bodies.currentCellChanged.connect(self.show_body)
        self.bonds.currentCellChanged.connect(self.show_bond)
        self.bodies.setCurrentCell(0, 0)
        self.bonds.setCurrentCell(0, 0)

    @staticmethod
    def vector(values):
        return ", ".join(f"{value:.9g}" for value in values)

    def show_body(self, *_):
        row = self.review.bodies[self.bodies.currentRow()]
        self.body_detail.setPlainText(
            f"{row['name']} | {row['material']['name']}\nVolume [m³]: {row['volume_m3']:.9g}\n"
            f"Applied force XYZ [N]: {self.vector(row['applied_force_n'])}\n"
            f"Support reaction XYZ [N]: {self.vector(row['support_reaction_n'])}\n"
            f"Net bonded-interface force XYZ [N]: {self.vector(row['interface_force_n'])}\n"
            f"Force balance relative residual: {row['force_balance_relative']:.9g}\n"
            f"Moment balance relative residual: {row['moment_balance_relative']:.9g}")

    def show_bond(self, *_):
        row = self.review.bonds[self.bonds.currentRow()]
        self.bond_detail.setPlainText(
            f"{row['name']}: {row['body_a']} ↔ {row['body_b']} | {len(row['nodes'])} shared nodes\n"
            f"Force on {row['body_a']} XYZ [N]: {self.vector(row['force_on_a_n'])}\n"
            f"Force on {row['body_b']} XYZ [N]: {self.vector(row['force_on_b_n'])}\n"
            f"Moment on {row['body_a']} XYZ [N m]: {self.vector(row['moment_on_a_nm'])}\n"
            f"Moment on {row['body_b']} XYZ [N m]: {self.vector(row['moment_on_b_nm'])}\n"
            "Moments use the mesh-node centroid as origin (recorded in CSV summary).\n"
            "Forces are stress-integrated consistent nodal forces, not pointwise interface tractions.\n"
            "Shared displacement degrees of freedom enforce continuity.")

    def create_spatial(self):
        if self.spatial is not None:
            return
        try:
            from .assembly_spatial_ui import AssemblySpatialPanel

            panel = AssemblySpatialPanel(self.review, self)
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL spatial review unavailable", str(exc))
            return
        self.spatial = panel
        self.open_spatial.hide()
        self.spatial_layout.takeAt(1)
        self.spatial_layout.addWidget(panel, 1)

    def export_csv(self):
        path = Q.QFileDialog.getExistingDirectory(self, "CSV export outside immutable archive")
        if path:
            try:
                self.status.setText(str(self.review.export_csv(path)))
            except Exception as exc:
                Q.QMessageBox.critical(self, "ANVIL export refused", str(exc))

    def export_vtu(self):
        path, _ = Q.QFileDialog.getSaveFileName(self, "New VTU export outside immutable archive", "assembly.vtu", "VTU (*.vtu)")
        if path:
            try:
                self.status.setText(str(self.review.export_vtu(path)))
            except Exception as exc:
                Q.QMessageBox.critical(self, "ANVIL export refused", str(exc))

    def done(self, result):
        if self.spatial is not None:
            self.spatial.close()
        super().done(result)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="ANVIL checked bonded assembly review")
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    review = AssemblyReview(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = AssemblyReviewDialog(review)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
