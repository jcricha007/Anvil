"""Read-only native temperatures and heat budgets; VTK is optional."""

from PySide6 import QtWidgets as Q
from .archive_identity_ui import archive_identity_label
from .assembly_review_ui import populate
from .thermal_solid_review import ThermalSolidReview


class ThermalSolidReviewDialog(Q.QDialog):
    def __init__(self, review, parent=None):
        super().__init__(parent)
        self.review, self.spatial = review, None
        self.setWindowTitle("ANVIL | Checked 3D steady thermal results")
        self.resize(1150,800)
        layout = Q.QVBoxLayout(self)
        layout.addWidget(archive_identity_label(review.directory, review.request_sha256))
        notice = Q.QLabel("Steady conduction with perfect thermal interfaces. Temperatures: Kelvin. "
                         "Heat rates: watts, positive entering the named body. Flux is recovered from native temperature.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.tabs = Q.QTabWidget()
        layout.addWidget(self.tabs,1)
        body_page = Q.QWidget()
        body_layout = Q.QVBoxLayout(body_page)
        self.bodies = Q.QTableWidget()
        populate(self.bodies, review.bodies, [("name","Body"),("conductivity_w_mk","Conductivity [W/(m K)]"),
            ("elements","Elements"),("minimum_temperature_k","Nodal min [K]"),("maximum_temperature_k","Nodal max [K]"),
            ("max_ip_heat_flux_w_m2","Max recovered IP |q| [W/m²]")])
        body_layout.addWidget(self.bodies,1)
        self.body_detail = Q.QPlainTextEdit()
        self.body_detail.setReadOnly(True)
        body_layout.addWidget(self.body_detail)
        self.tabs.addTab(body_page,"Bodies and heat budgets")
        self.interfaces = Q.QTableWidget()
        populate(self.interfaces,review.interfaces,[("name","Interface"),("body_a","Body A"),("body_b","Body B"),
            ("heat_into_a_w","Heat into A [W]"),("heat_into_b_w","Heat into B [W]"),
            ("action_reaction_error_w","Max nodal imbalance [W]")])
        self.tabs.addTab(self.interfaces,"Interface heat transfer")
        self.boundaries = Q.QTableWidget()
        rows = [dict(b, imposed_heat_into_solid_w="See body temperature heat budget" if b["imposed_heat_into_solid_w"] is None
                     else b["imposed_heat_into_solid_w"]) for b in review.boundaries]
        populate(self.boundaries,rows,[("region","Region"),("kind","Condition"),("area_m2","Area [m²]"),
            ("mean_temperature_k","Area mean [K]"),("imposed_heat_into_solid_w","Natural heat into solid [W]")])
        self.tabs.addTab(self.boundaries,"Exterior boundaries")
        self.spatial_tab = Q.QWidget()
        self.spatial_layout = Q.QVBoxLayout(self.spatial_tab)
        self.open_spatial = Q.QPushButton("Open 3D temperature and heat-flux view")
        self.open_spatial.clicked.connect(self.create_spatial)
        self.spatial_layout.addWidget(self.open_spatial)
        self.spatial_layout.addStretch()
        self.tabs.addTab(self.spatial_tab,"Spatial results")
        checks = Q.QTableWidget()
        populate(checks,review.checks,[("name","Check (units in name)"),("error","Error"),("limit","Allowed limit")])
        self.tabs.addTab(checks,"Checks")
        scope = Q.QPlainTextEdit("\n\n".join(review.warnings))
        scope.setReadOnly(True)
        self.tabs.addTab(scope,"Scope")
        buttons = Q.QHBoxLayout()
        layout.addLayout(buttons)
        for label, callback in [("Export CSV",self.export_csv),("Export VTU",self.export_vtu),("Close",self.reject)]:
            button = Q.QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        self.status = Q.QLabel("Native output replayed; temperature and heat-balance checks passed. Read-only review.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.bodies.currentCellChanged.connect(self.show_body)
        self.bodies.setCurrentCell(0,0)

    def show_body(self,*_):
        row = self.review.bodies[self.bodies.currentRow()]
        self.body_detail.setPlainText(f"{row['name']} | volume [m³]: {row['volume_m3']:.9g}\n" + "\n".join(
            f"{label}: {row[key]:.9g}" for key,label in [
                ("generated_heat_w","Generated heat [W]"),
                ("natural_boundary_heat_into_body_w","Flux / convection heat into body [W]"),
                ("prescribed_temperature_heat_into_body_w","Prescribed-temperature heat into body [W]"),
                ("interface_heat_into_body_w","Interface heat into body [W]"),
                ("heat_balance_error_w","Absolute heat imbalance [W]")]))

    def create_spatial(self):
        if self.spatial is not None:
            return
        try:
            from .thermal_solid_spatial_ui import ThermalSolidSpatialPanel
            panel = ThermalSolidSpatialPanel(self.review,self)
        except Exception as exc:
            Q.QMessageBox.critical(self,"ANVIL spatial review unavailable",str(exc))
            return
        self.spatial = panel
        self.open_spatial.hide()
        self.spatial_layout.takeAt(1)
        self.spatial_layout.addWidget(panel,1)

    def export_csv(self):
        path = Q.QFileDialog.getExistingDirectory(self,"CSV export outside immutable thermal archive")
        if path:
            try:
                self.status.setText(str(self.review.export_csv(path)))
            except Exception as exc:
                Q.QMessageBox.critical(self,"ANVIL export refused",str(exc))

    def export_vtu(self):
        path,_ = Q.QFileDialog.getSaveFileName(self,"New VTU outside immutable thermal archive","thermal.vtu","VTU (*.vtu)")
        if path:
            try:
                self.status.setText(str(self.review.export_vtu(path)))
            except Exception as exc:
                Q.QMessageBox.critical(self,"ANVIL export refused",str(exc))

    def done(self,result):
        if self.spatial is not None:
            self.spatial.close()
        super().done(result)


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="ANVIL checked steady thermal solid review")
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    review = ThermalSolidReview(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = ThermalSolidReviewDialog(review)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
