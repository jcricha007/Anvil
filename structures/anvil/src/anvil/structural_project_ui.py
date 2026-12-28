"""Editable mesh-bound projects and read-only checked case comparisons."""

from copy import deepcopy
import json
from PySide6 import QtCore, QtWidgets as Q
from .models import CaseError
from .structural_projects import StructuralProject, project_from_case
from .structural_project_runs import (
    read_structural_project_run,
    export_structural_project_csv,
    export_structural_project_vtu,
)


def _editable(headers):
    t = Q.QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.horizontalHeader().setSectionResizeMode(Q.QHeaderView.ResizeMode.Stretch)
    return t


def _fill(table, rows):
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            table.setItem(i, j, Q.QTableWidgetItem("" if value is None else str(value)))


def _rows(table):
    return [
        [
            table.item(i, j).text().strip() if table.item(i, j) else ""
            for j in range(table.columnCount())
        ]
        for i in range(table.rowCount())
    ]


def _page(table, tabs, label, add=None):
    page = Q.QWidget()
    layout = Q.QVBoxLayout(page)
    layout.addWidget(table)
    if add is not None:
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        button = Q.QPushButton("Add row")
        button.clicked.connect(add)
        actions.addWidget(button)
        button = Q.QPushButton("Remove selected row")
        button.clicked.connect(
            lambda: (
                table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None
            )
        )
        actions.addWidget(button)
    tabs.addTab(page, label)
    return layout


class _Message(Q.QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMinimumHeight(48)
        self.setMaximumHeight(78)

    def setText(self, value):
        self.setPlainText(value)

    def text(self):
        return self.toPlainText()


class StructuralProjectEditor(Q.QDialog):
    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | Structural load-case project")
        self.resize(1180, 840)
        self.data = project.model_dump(mode="json")
        self.index = 0
        self.result_project = None
        layout = Q.QVBoxLayout(self)
        note = Q.QLabel(
            "Linear elastic solids and conforming perfect bonds. Translations in metres; blank axes are free.\n"
            "Selections belong to this exact mesh. Remeshing requires rebuilding selections. Cases/factors are independent solves, not time history."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.name = Q.QLineEdit(project.name)
        layout.addWidget(self.name)
        tabs = self.tabs = Q.QTabWidget()
        layout.addWidget(tabs)
        self.selections = _editable(
            [
                "Name",
                "Kind: nodes / faces",
                "Node IDs / element:face pairs",
            ]
        )
        _fill(
            self.selections,
            [
                [
                    name,
                    "faces" if s.faces else "nodes",
                    ",".join(f"{e}:{f}" for e, f in s.faces)
                    if s.faces
                    else ",".join(map(str, s.nodes)),
                ]
                for name, s in project.selections.items()
            ],
        )
        sel_layout = _page(
            self.selections,
            tabs,
            "Named selections",
            lambda: self.selections.insertRow(self.selections.rowCount()),
        )
        for col in (0, 1):
            self.selections.horizontalHeader().setSectionResizeMode(
                col, Q.QHeaderView.ResizeMode.ResizeToContents
            )
        sel_layout.addWidget(
            Q.QLabel(
                "Comma-separated entries. Nodes and elements start at 0; local faces are 1–4. Double-click a cell to edit the complete list."
            )
        )
        alias = Q.QPushButton("Add selection from an existing mesh face region…")
        alias.clicked.connect(self.add_face_selection)
        sel_layout.addWidget(alias)
        self.materials = _editable(
            [
                "Body",
                "Material",
                "Young's modulus [Pa]",
                "Poisson ratio",
                "Elements (read-only)",
            ]
        )
        _fill(
            self.materials,
            [
                [
                    b.name,
                    b.material.name,
                    b.material.young_modulus_pa,
                    b.material.poisson_ratio,
                    len(b.elements),
                ]
                for b in project.bodies
            ],
        )
        for i in range(self.materials.rowCount()):
            self.materials.item(i, 0).setFlags(
                self.materials.item(i, 0).flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable
            )
            self.materials.item(i, 4).setFlags(
                self.materials.item(i, 4).flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable
            )
        _page(self.materials, tabs, "Body materials")
        self.bonds = _editable(["Connection name", "Body A", "Body B"])
        _fill(self.bonds, [[b.name, b.body_a, b.body_b] for b in project.bonds])
        bonds_layout = _page(
            self.bonds,
            tabs,
            "Conforming bonds",
            lambda: self.bonds.insertRow(self.bonds.rowCount()),
        )
        bonds_layout.addWidget(
            Q.QLabel(
                "Perfect shared-node bonds only. Every existing cross-body interface must be declared; adding a row does not join separated meshes."
            )
        )
        case_page = Q.QWidget()
        case_layout = Q.QVBoxLayout(case_page)
        tabs.addTab(case_page, "Load cases")
        selector = Q.QHBoxLayout()
        case_layout.addLayout(selector)
        self.case_combo = Q.QComboBox()
        self.case_combo.addItems([c.name for c in project.cases])
        selector.addWidget(self.case_combo)
        duplicate = Q.QPushButton("Duplicate case")
        duplicate.clicked.connect(self.duplicate)
        selector.addWidget(duplicate)
        delete = Q.QPushButton("Delete case")
        delete.clicked.connect(self.delete_case)
        selector.addWidget(delete)
        form = Q.QFormLayout()
        case_layout.addLayout(form)
        self.case_name = Q.QLineEdit()
        self.case_name.editingFinished.connect(
            lambda: self.case_combo.setItemText(
                self.index, self.case_name.text().strip()
            )
        )
        form.addRow("Case name", self.case_name)
        self.factors = Q.QLineEdit()
        form.addRow("Increasing factors, e.g. 0.25, 0.5, 1", self.factors)
        self.boundaries = _editable(
            [
                "Boundary name",
                "Named selection",
                "Ux [m]; blank = free",
                "Uy [m]; blank = free",
                "Uz [m]; blank = free",
            ]
        )
        self.loads = _editable(
            [
                "Named selection",
                "Total Fx [N]",
                "Total Fy [N]",
                "Total Fz [N]",
                "Inward pressure [Pa]",
            ]
        )
        inner = Q.QTabWidget()
        case_layout.addWidget(inner)
        _page(
            self.boundaries,
            inner,
            "Prescribed motion / supports",
            lambda: self.boundaries.insertRow(self.boundaries.rowCount()),
        )
        _page(
            self.loads,
            inner,
            "Forces / pressure",
            lambda: self.loads.insertRow(self.loads.rowCount()),
        )
        case_layout.addWidget(
            Q.QLabel(
                "Face resultants use consistent quadratic integration. Node-selection resultants are shared equally. Use force OR pressure per row."
            )
        )
        self.message = _Message()
        layout.addWidget(self.message)
        buttons = Q.QHBoxLayout()
        layout.addLayout(buttons)
        for label, slot in [
            ("Validate project", self.validate_ui),
            ("Save project…", self.save),
            ("VALINOR…", self.open_valinor),
            ("Solve all cases", self.solve),
        ]:
            b = Q.QPushButton(label)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        self._close_button = Q.QPushButton("Close")
        self._close_button.clicked.connect(self.reject)
        buttons.addWidget(self._close_button)
        self.load_case(0)
        self.case_combo.currentIndexChanged.connect(self.switch_case)
        self._saved_editor_state = self._editor_state()

    def add_face_selection(self):
        region, ok = Q.QInputDialog.getItem(
            self,
            "Mesh face region",
            "Region",
            list(self.data["mesh"]["face_regions"]),
            0,
            False,
        )
        if not ok:
            return
        name, ok = Q.QInputDialog.getText(
            self, "Selection name", "Unique identifier", text=region + "_copy"
        )
        if not ok:
            return
        i = self.selections.rowCount()
        self.selections.insertRow(i)
        for j, v in enumerate(
            [
                name,
                "faces",
                ",".join(
                    f"{e}:{f}" for e, f in self.data["mesh"]["face_regions"][region]
                ),
            ]
        ):
            self.selections.setItem(i, j, Q.QTableWidgetItem(v))

    def _case_from_fields(self):
        def component(text):
            return None if not text else float(text)

        return dict(
            name=self.case_name.text().strip(),
            factors=[float(v.strip()) for v in self.factors.text().split(",")],
            boundaries=[
                dict(
                    name=row[0],
                    selection=row[1],
                    displacement_m=[component(v) for v in row[2:]],
                )
                for row in _rows(self.boundaries)
            ],
            loads=[
                dict(
                    selection=row[0],
                    total_force_n=[float(v or 0) for v in row[1:4]],
                    pressure_pa=float(row[4] or 0),
                )
                for row in _rows(self.loads)
            ],
        )

    def store_case(self):
        self.data["cases"][self.index] = self._case_from_fields()

    def _editor_state(self):
        # Compare only editable inputs; do not revalidate or copy the mesh.
        try:
            active = self._case_from_fields()
        except ValueError:
            # An unfinished numeric edit still needs protection on close.
            active = None
        cases = [
            active if index == self.index else case
            for index, case in enumerate(self.data["cases"])
        ]
        return (
            self.name.text().strip(),
            _rows(self.selections),
            _rows(self.materials),
            _rows(self.bonds),
            deepcopy(cases),
        )

    def load_case(self, index):
        self.index = index
        c = self.data["cases"][index]
        self.case_name.setText(c["name"])
        self.factors.setText(", ".join(map(str, c["factors"])))
        _fill(
            self.boundaries,
            [
                [b["name"], b["selection"], *b["displacement_m"]]
                for b in c["boundaries"]
            ],
        )
        _fill(
            self.loads,
            [
                [b["selection"], *b["total_force_n"], b["pressure_pa"]]
                for b in c["loads"]
            ],
        )

    def switch_case(self, index):
        if index < 0:
            return
        try:
            self.store_case()
            self.load_case(index)
        except Exception as exc:
            self.message.setText(str(exc))
            self.case_combo.blockSignals(True)
            self.case_combo.setCurrentIndex(self.index)
            self.case_combo.blockSignals(False)
        else:
            self.message.setText("")

    def refresh_cases(self, index):
        self.case_combo.blockSignals(True)
        self.case_combo.clear()
        self.case_combo.addItems([c["name"] for c in self.data["cases"]])
        self.case_combo.setCurrentIndex(index)
        self.case_combo.blockSignals(False)
        self.load_case(index)

    def duplicate(self):
        try:
            self.store_case()
            c = deepcopy(self.data["cases"][self.index])
            base = c["name"][:30] + "_copy"
            name = base
            i = 2
            while name in {v["name"] for v in self.data["cases"]}:
                name = base + str(i)
                i += 1
            c["name"] = name
            self.data["cases"].append(c)
            self.refresh_cases(len(self.data["cases"]) - 1)
        except Exception as exc:
            self.message.setText(str(exc))

    def delete_case(self):
        if len(self.data["cases"]) > 1:
            self.data["cases"].pop(self.index)
            self.refresh_cases(0)

    def project(self):
        self.store_case()
        data = deepcopy(self.data)
        data["name"] = self.name.text().strip()
        selections = {}
        for name, kind, entries in _rows(self.selections):
            if name in selections:
                raise CaseError("Duplicate selection name: " + name)
            parts = [p.strip() for p in entries.split(",") if p.strip()]
            if kind == "nodes":
                selections[name] = dict(nodes=[int(p) for p in parts])
            elif kind == "faces":
                selections[name] = dict(
                    faces=[list(map(int, p.split(":"))) for p in parts]
                )
            else:
                raise CaseError("Selection kind must be nodes or faces.")
        data["selections"] = selections
        for body, row in zip(data["bodies"], _rows(self.materials)):
            body["material"].update(
                name=row[1], young_modulus_pa=float(row[2]), poisson_ratio=float(row[3])
            )
        data["bonds"] = [
            dict(name=name, body_a=a, body_b=b, kind="shared_nodes")
            for name, a, b in _rows(self.bonds)
        ]
        return StructuralProject.model_validate(data)

    def validate_ui(self):
        try:
            p = self.project()
            from .structural_projects import compile_case

            for case in p.cases:
                compile_case(p, case, case.factors[0]).require_excitation()
            self.message.setText(
                f"Valid project: {len(p.bodies)} bodies, {len(p.cases)} cases, {sum(len(c.factors) for c in p.cases)} native solves."
            )
        except Exception as exc:
            self.message.setText(str(exc))

    def open_valinor(self):
        from .valinor_ui import ProjectDialog

        ProjectDialog(self, current=self.project).exec()

    def save(self):
        try:
            p = self.project()
            path, _ = Q.QFileDialog.getSaveFileName(
                self,
                "Save structural project",
                "structural-project.json",
                "JSON (*.json)",
            )
            if path:
                from .io import write_json_record

                write_json_record(p, path)
                self._saved_editor_state = self._editor_state()
                self.message.setText("Project saved: " + path)
                return True
        except Exception as exc:
            self.message.setText(str(exc))
        return False

    def reject(self):
        # A title-bar close can arrive before the table delegate loses focus.
        focus = self.focusWidget()
        if focus is not None and any(
            table.isAncestorOf(focus)
            for table in (
                self.selections, self.materials, self.bonds, self.boundaries, self.loads
            )
        ):
            self._close_button.setFocus()
        if self._editor_state() != self._saved_editor_state:
            buttons = Q.QMessageBox.StandardButton
            choice = Q.QMessageBox.question(
                self,
                "Unsaved structural project",
                "Save your structural project changes before closing?",
                buttons.Save | buttons.Discard | buttons.Cancel,
                buttons.Cancel,
            )
            if choice == buttons.Save:
                if not self.save():
                    return
            elif choice != buttons.Discard:
                return
        super().reject()

    def solve(self):
        try:
            self.result_project = self.project()
            from .structural_projects import compile_case

            for case in self.result_project.cases:
                compile_case(
                    self.result_project, case, case.factors[0]
                ).require_excitation()
            self.accept()
        except Exception as exc:
            self.message.setText(str(exc))


class StructuralProjectReview(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent)
        self.loaded = loaded
        self.spatial_window = None
        self.setWindowTitle("ANVIL | Checked displacement and load-case results")
        self.resize(1240, 850)
        layout = Q.QVBoxLayout(self)
        info = Q.QLabel(
            "Every case replayed from native output. Reaction forces include prescribed-motion actuators.\n"
            + str(loaded["directory"])
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.table = _editable(
            [
                "Case",
                "Factor",
                "Max |U| [m]",
                "Max IP von Mises [Pa]",
                "Strain energy [J]",
                "Force work [J]",
                "Motion work [J]",
            ]
        )
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        _fill(
            self.table,
            [
                [
                    f"{r[k]:.9g}" if isinstance(r[k], float) else r[k]
                    for k in (
                        "case",
                        "factor",
                        "max_displacement_m",
                        "max_ip_von_mises_pa",
                        "strain_energy_j",
                        "applied_force_work_j",
                        "prescribed_reaction_work_j",
                    )
                ]
                for r in loaded["result"]["rows"]
            ],
        )
        layout.addWidget(self.table, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 1)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        self.monitor = Q.QComboBox()
        controls.addWidget(self.monitor)
        self.axis = Q.QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        controls.addWidget(self.axis)
        for case in loaded["project"].cases:
            for b in case.boundaries:
                self.monitor.addItem(case.name + " / " + b.name, (case.name, b.name))
        moving = [
            (c.name, b.name, next(i for i, v in enumerate(b.displacement_m) if v))
            for c in loaded["project"].cases
            for b in c.boundaries
            if any(b.displacement_m)
        ]
        if moving:
            case_name, boundary_name, axis = moving[0]
            for i in range(self.monitor.count()):
                if self.monitor.itemData(i) == (case_name, boundary_name):
                    self.monitor.setCurrentIndex(i)
                    self.axis.setCurrentIndex(axis)
                    break
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self.figure = Figure(figsize=(8, 2.5), tight_layout=True)
        self.canvas = FigureCanvasQTAgg(self.figure)
        layout.addWidget(self.canvas, 2)
        self.monitor.currentIndexChanged.connect(self.plot_response)
        self.axis.currentIndexChanged.connect(self.plot_response)
        self.table.currentCellChanged.connect(lambda *args: self.select_row())
        note = Q.QLabel(
            loaded["result"]["convention"]
            + "\nReaction/displacement ratios include other loads when present; they are not an isolated component stiffness. Strain limit: 1%."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.message = _Message()
        layout.addWidget(self.message)
        buttons = Q.QHBoxLayout()
        layout.addLayout(buttons)
        for title, slot in [
            ("Review spatial result", self.open_spatial),
            ("Export checked CSV", self.csv),
            ("Export selected VTU", self.vtu),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(title)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        self.table.setCurrentCell(0, 0)
        self.plot_response()

    def checked(self):
        return read_structural_project_run(
            self.loaded["directory"], expected_report=self.loaded["report"]
        )

    def select_row(self):
        i = self.table.currentRow()
        if i < 0:
            return
        row = self.loaded["result"]["rows"][i]
        lines = [
            f"{row['case']} | factor {row['factor']}",
            f"Maximum principal strain: {row['maximum_principal_strain']:.9g} (limit 0.01)",
        ]
        for b in row["boundaries"]:
            lines.append(
                f"{b['name']} | prescribed XYZ [m]: {b['displacement_m']} | reaction XYZ [N]: {b['reaction_n']}"
            )
        child = self.loaded["children"][i]["result"]
        for b in child.get("bonds", []):
            lines.append(
                f"Bond {b['name']} ({b['body_a']} / {b['body_b']}) | force on A [N]: {b['force_on_a_n']} | force on B [N]: {b['force_on_b_n']}"
            )
        lines += ["Physical relative checks (limit 2e-4):"] + [
            f"  {k}: {v:.9g}" for k, v in row["checks"].items()
        ]
        self.detail.setPlainText("\n".join(lines))

    def plot_response(self):
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        selected = self.monitor.currentData()
        if selected:
            name, boundary = selected
            axis = self.axis.currentIndex()
            points = []
            for r in self.loaded["result"]["rows"]:
                if r["case"] == name:
                    b = next(b for b in r["boundaries"] if b["name"] == boundary)
                    value = b["displacement_m"][axis]
                    if value is not None:
                        points.append((value, b["reaction_n"][axis]))
            if points:
                x, y = zip(*points)
                ax.plot(x, y, "o-")
            else:
                ax.text(
                    0.5,
                    0.5,
                    "Selected axis is free",
                    transform=ax.transAxes,
                    ha="center",
                )
            ax.set_xlabel("Prescribed " + "XYZ"[axis] + " displacement [m]")
            ax.set_ylabel("Reaction on model [N]")
            ax.set_title(name + " / " + boundary)
            ax.grid(True)
        self.canvas.draw_idle()

    def open_spatial(self):
        try:
            from .structural_spatial_ui import DisplacementSpatialWindow

            loaded = self.checked()
            i = self.table.currentRow()
            if i < 0:
                raise CaseError("Select a result row.")
            if self.spatial_window is not None:
                self.spatial_window.close()
            self.spatial_window = DisplacementSpatialWindow(loaded["children"][i], self)
            self.spatial_window.show()
        except Exception as exc:
            self.message.setText(str(exc))

    def csv(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "CSV outside immutable project archive"
        )
        if path:
            try:
                self.message.setText(
                    "Exported "
                    + str(
                        export_structural_project_csv(
                            self.loaded["directory"],
                            path,
                            expected_report=self.loaded["report"],
                        )
                    )
                )
            except Exception as exc:
                self.message.setText(str(exc))

    def vtu(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "New VTU outside immutable project archive", "case.vtu", "VTU (*.vtu)"
        )
        if path:
            try:
                self.message.setText(
                    "Exported "
                    + str(
                        export_structural_project_vtu(
                            self.loaded["directory"],
                            path,
                            row=self.table.currentRow(),
                            expected_report=self.loaded["report"],
                        )
                    )
                )
            except Exception as exc:
                self.message.setText(str(exc))

    def done(self, result):
        if self.spatial_window is not None:
            self.spatial_window.close()
        super().done(result)


class StructuralProjectWorkbenchMixin:
    def edit_structural_project_ui(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self,
            "Open structural project or solid/assembly request",
            "",
            "JSON (*.json)",
        )
        if not path:
            return
        try:
            from .io import read_utf8_text
            from .assemblies import BondedAssemblyCase
            from .solids import SolidCase

            data = json.loads(read_utf8_text(path))
            if not isinstance(data, dict):
                raise CaseError("Expected a project or request JSON object, not a list or scalar.")
            p = (
                StructuralProject.model_validate(data)
                if data.get("kind") == "structural_project"
                else project_from_case(
                    (
                        BondedAssemblyCase
                        if data.get("kind") == "bonded_assembly"
                        else SolidCase
                    ).model_validate(data)
                )
            )
            self.show_structural_editor(p)
        except Exception as exc:
            self.error(exc)

    def new_structural_project_ui(self):
        try:
            self.show_structural_editor(project_from_case(self.active_case()))
        except Exception as exc:
            self.error(exc)

    def show_structural_editor(self, project):
        dialog = StructuralProjectEditor(project, self)
        if dialog.exec() == Q.QDialog.DialogCode.Accepted:
            self.start_job(
                "structural-project",
                dialog.result_project,
                executable=self.value("executable") or None,
            )

    def open_structural_project_ui(self):
        path = Q.QFileDialog.getExistingDirectory(
            self, "Review checked structural project"
        )
        if path:
            try:
                StructuralProjectReview(read_structural_project_run(path), self).exec()
            except Exception as exc:
                self.error(exc)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("directory")
    args = parser.parse_args(argv)
    loaded = read_structural_project_run(args.directory)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = StructuralProjectReview(loaded)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
