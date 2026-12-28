"""Nonlinear request authoring; native computation stays in solid_jobs."""

from PySide6 import QtWidgets as Q
from .solid_nonlinear import SolidNonlinearRequest


class NonlinearSettings(Q.QWidget):
    """SI controls sharing the CLI/API request validation, with no VTK import."""

    def __init__(self, parent=None):
        super().__init__(parent)
        form = Q.QFormLayout(self)
        self.fields = {}
        for key, label, default in [
            ("initial_increment", "Initial load increment", "0.1"),
            ("minimum_increment", "Minimum load increment", "1e-6"),
            ("maximum_increment", "Maximum load increment", "0.1"),
            ("maximum_increments", "Maximum increments (1–200)", "100"),
            ("timeout_s", "Native timeout [s]", "300"),
        ]:
            entry = Q.QLineEdit(default)
            self.fields[key] = entry
            form.addRow(label, entry)
        note = Q.QLabel(
            "Large-deformation C3D10 solids with dead forces. "
            "Load factor is pseudo-time. Pressure/follower loads and contact "
            "are unsupported. Select the CalculiX 2.23 executable in Solve."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.curve = Q.QTableWidget(0, 2)
        self.curve.setHorizontalHeaderLabels(["True yield stress [Pa]", "Plastic strain [1]"])
        self.curve.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeMode.Stretch)
        self.curve.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
        self.curve.setMinimumHeight(150)
        form.addRow(Q.QLabel("Isotropic hardening curve"))
        form.addRow(self.curve)
        buttons = Q.QHBoxLayout()
        for title, callback in [("Add point", self.add_point), ("Remove selected", self.remove_points)]:
            button = Q.QPushButton(title)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        form.addRow(buttons)
        info = Q.QLabel(
            "Empty table: elastic material. Plasticity requires at least two "
            "points, starting at zero equivalent plastic strain. Enter true "
            "yield stress and equivalent plastic strain, not engineering stress "
            "or total strain. Material values must come from your material data."
        )
        info.setWordWrap(True)
        form.addRow(info)

    def add_point(self):
        if self.curve.rowCount() < 100:
            self.curve.insertRow(self.curve.rowCount())

    def remove_points(self):
        for row in sorted({i.row() for i in self.curve.selectedIndexes()}, reverse=True):
            self.curve.removeRow(row)

    def request(self, case):
        values = {}
        for key, entry in self.fields.items():
            try:
                values[key] = int(entry.text()) if key == "maximum_increments" else float(entry.text())
            except ValueError as exc:
                raise ValueError(f"Invalid {key.replace('_', ' ')}.") from exc
        points = []
        for row in range(self.curve.rowCount()):
            point = {}
            for col, key in enumerate(("true_yield_stress_pa", "equivalent_plastic_strain")):
                item = self.curve.item(row, col)
                try:
                    point[key] = float(item.text()) if item else float("")
                except ValueError as exc:
                    raise ValueError(f"Complete both values in plastic curve row {row + 1}.") from exc
            points.append(point)
        return SolidNonlinearRequest(case=case, plastic_curve=points, **values)

    def load_request(self, request):
        request = SolidNonlinearRequest.validated(request)
        for key, entry in self.fields.items():
            entry.setText(str(getattr(request, key)))
        self.curve.setRowCount(len(request.plastic_curve))
        for row, point in enumerate(request.plastic_curve):
            for col, value in enumerate((point.true_yield_stress_pa, point.equivalent_plastic_strain)):
                self.curve.setItem(row, col, Q.QTableWidgetItem(str(value)))


class NonlinearWorkbenchMixin:
    def build_nonlinear(self):
        panel = Q.QWidget()
        form = Q.QFormLayout(panel)
        self.nonlinear_settings = NonlinearSettings()
        form.addRow(self.nonlinear_settings)
        self.controls.append(self.nonlinear_settings)
        self._button(form, "Solve nonlinear static", self.solve_nonlinear_ui)
        note = Q.QLabel(
            "Choose Nonlinear static in Solve before saving a request or "
            "exporting its input. Checked results open in the increment review "
            "dialog with CSV/VTU export. The main viewport shows the reference mesh."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.toolbox.addItem(self.scroll_panel(panel), "Nonlinear static settings")

    def active_nonlinear(self):
        if self.geometry_dirty:
            raise ValueError("Generate the changed geometry before creating a nonlinear request.")
        return self.nonlinear_settings.request(self.active_case())

    def solve_nonlinear_ui(self):
        if self.busy:
            return
        try:
            request = self.active_nonlinear()
            self.inputs["analysis"].setCurrentText("Nonlinear static")
            self.invalidate_eigen()
            self.loaded = None
            self.case = request.case
            self.refresh_tree()
            self.redraw()
            self.start_job("nonlinear", request, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def load_nonlinear_model(self, request):
        request = SolidNonlinearRequest.validated(request)
        self.set_mesh(request.case.mesh)
        self.case = request.case
        self.inputs["analysis"].setCurrentText("Nonlinear static")
        self.inputs["E"].setText(str(request.case.material.young_modulus_pa))
        self.inputs["nu"].setText(str(request.case.material.poisson_ratio))
        self.nonlinear_settings.load_request(request)
        self.refresh_tree()
        self.redraw()
        self.statusBar().showMessage("Nonlinear request loaded; no solver has run.")

    def show_nonlinear_review(self, review):
        from .nonlinear_review_ui import NonlinearReviewDialog

        self.statusBar().showMessage(f"Checked nonlinear archive: {review.directory}")
        NonlinearReviewDialog(review, self).exec()
