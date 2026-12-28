"""Thermal origin, reference temperature, strains and checked structural response."""

from PySide6 import QtWidgets as Q
from .assembly_review_ui import AssemblyReviewDialog, populate
from .thermoelastic_review import ThermoelasticReview


class ThermoelasticReviewDialog(AssemblyReviewDialog):
    def __init__(self, review, parent=None):
        super().__init__(review, parent)
        self.setWindowTitle("ANVIL — checked sequential 3D thermoelastic results")
        self.layout().itemAt(0).widget().setText(
            f"Steady temperatures → linear thermal expansion and mechanical loads. Stress-free reference: {review.reference_temperature_k:.9g} K. "
            "Read-only native results; deformation scale changes display only.")
        self.open_spatial.setText("Open 3D thermoelastic view")
        self.tabs.widget(3).setPlainText("Physical check utilization (error / limit; each must be ≤ 1):\n\n"+
            "\n".join(f"{k}: {v:.9g}  [error {review._result['errors'][k]:.9g}; limit {review._result['error_limits'][k]:.9g}]"
                      for k, v in review.checks.items()))
        source = Q.QPlainTextEdit(
            "Thermal source is embedded and independently replayed. Identical mesh and body assignments; no interpolation.\n\n"
            f"Thermal request SHA-256: {review._case.thermal_request_sha256}\n"
            f"Thermal report SHA-256: {review._case.thermal_report_sha256}\n\n"
            f"Elastic strain energy [J]: {review._result['strain_energy_j']:.9g}\n"
            f"Thermal strain work [J]: {review._result['thermal_strain_work_j']:.9g}\n"
            f"Applied force work [J]: {review._result['external_work_j']:.9g}\n"
            "Balance: 2 × elastic energy + thermal strain work = applied force work.")
        source.setReadOnly(True)
        self.tabs.addTab(source, "Thermal source and energy")
        self.status.setText("Thermal source and CalculiX result both passed independent replay. Read-only review.")

    def show_body(self, *_):
        super().show_body()
        row = self.review.bodies[self.bodies.currentRow()]
        self.body_detail.appendPlainText(
            f"Expansion coefficient [1/K]: {row['expansion_per_k']:.9g}\n"
            f"Stress-free reference [K]: {row['reference_temperature_k']:.9g}\n"
            f"Nodal temperature range [K]: {row['minimum_temperature_k']:.9g} – {row['maximum_temperature_k']:.9g}")


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="ANVIL checked sequential thermoelastic review")
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    review = ThermoelasticReview(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = ThermoelasticReviewDialog(review)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
