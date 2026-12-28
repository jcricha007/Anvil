"""Read-only modal mass and mesh-tracking review."""

from PySide6 import QtCore, QtWidgets as Q
from .eigen_archives import read_eigen_run, export_eigen_csv
from .modal_study_archives import read_modal_study, export_modal_study_csv


def _table(columns, rows):
    table = Q.QTableWidget(len(rows), len(columns))
    table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(Q.QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(Q.QAbstractItemView.SelectionMode.SingleSelection)
    table.setHorizontalHeaderLabels(columns)
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            table.setItem(
                i,
                j,
                Q.QTableWidgetItem(
                    f"{value:.7g}" if isinstance(value, float) else str(value)
                ),
            )
    table.resizeColumnsToContents()
    return table


class ModalParticipationDialog(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent)
        if loaded.get("participation") is None:
            raise ValueError("Open a checked modal run to review participation.")
        self.loaded = loaded
        self.setWindowTitle("ANVIL | Checked modal participation and effective mass")
        self.resize(1220, 740)
        layout = Q.QVBoxLayout(self)
        p = loaded["participation"]
        self.status = Q.QLabel(
            f"Physical mesh mass: {p['physical_mesh_mass_kg']:.9g} kg\n"
            "Free-DOF reference mass XYZ [kg]: "
            + ", ".join(f"{v:.9g}" for v in p["reference_mass_kg"])
            + "\n"
            + p["convention"]
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        columns = [
            "Mode",
            "Frequency [Hz]",
            "Effective X [%]",
            "Effective Y [%]",
            "Effective Z [%]",
            "Cumulative X [%]",
            "Cumulative Y [%]",
            "Cumulative Z [%]",
        ]
        rows = [
            [
                m["mode"],
                m["frequency_hz"],
                *["—" if x is None else 100 * x for x in m["effective_mass_fraction"]],
                *["—" if x is None else 100 * x for x in m["cumulative_mass_fraction"]],
            ]
            for m in p["modes"]
        ]
        self.table = _table(columns, rows)
        layout.addWidget(self.table, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 1)
        warning = Q.QLabel("\n".join(p["warnings"]))
        warning.setWordWrap(True)
        layout.addWidget(warning)
        self.message = Q.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        for title, slot in [
            ("Export checked modal CSV", self.export_csv),
            ("Close", self.reject),
        ]:
            b = Q.QPushButton(title)
            b.clicked.connect(slot)
            actions.addWidget(b)
        self.table.currentCellChanged.connect(self.select_row)
        self.table.setCurrentCell(0, 0)

    def select_row(self, index, *_):
        if index < 0:
            return
        p = self.loaded["participation"]
        m = p["modes"][index]
        self.detail.setPlainText(
            f"Mode {m['mode']} | {m['frequency_hz']:.9g} Hz\n"
            f"Unit-peak generalized mass [kg]: {m['unit_peak_generalized_mass_kg']:.9g}\n"
            "Mass-normalized participation XYZ [sqrt(kg)]: "
            + ", ".join(f"{x:.9g}" for x in m["participation_sqrt_kg"])
            + "\n"
            "Effective mass XYZ [kg]: "
            + ", ".join(f"{x:.9g}" for x in m["effective_mass_kg"])
            + "\n"
            f"Native participation table checks passed; maximum scaled error {max(p['checks'].values()):.6g}, limit {p['tolerance']:.6g}."
        )

    def export_csv(self):
        target = Q.QFileDialog.getExistingDirectory(
            self, "CSV outside immutable modal archive"
        )
        if not target:
            return
        try:
            checked = read_eigen_run(self.loaded["directory"])
            if checked["report"] != self.loaded["report"]:
                raise ValueError(
                    "Modal archive changed since review; reopen before export."
                )
            self.message.setText(
                "Checked modal CSV exported to "
                + str(export_eigen_csv(checked["directory"], target))
            )
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL modal export refused", str(exc))


class ModalStudyDialog(Q.QDialog):
    def __init__(self, loaded, parent=None):
        super().__init__(parent)
        self.loaded = loaded
        self.child_windows = []
        self.setWindowTitle("ANVIL | Checked modal mesh study")
        self.resize(1240, 840)
        layout = Q.QVBoxLayout(self)
        result = loaded["results"]
        met = "met" if result["criteria_met"] else "not met"
        self.status = Q.QLabel(
            f"Native runs completed and replayed. Mesh sensitivity criteria: {met}.\nStudy: {loaded['directory']}"
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = Q.QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(Q.QLabel("Level to review"))
        self.level = Q.QComboBox()
        for row in result["levels"]:
            self.level.addItem(
                f"{row['level']}: {row['elements']} elements | mesh size {row['mesh_size_m']:.6g} m"
            )
        self.level.setCurrentIndex(len(result["levels"]) - 1)
        controls.addWidget(self.level, 1)
        self.transition = Q.QComboBox()
        for t in result["transitions"]:
            self.transition.addItem(
                f"Compare level {t['previous_level']} → {t['current_level']}"
            )
        self.transition.setCurrentIndex(len(result["transitions"]) - 1)
        controls.addWidget(self.transition, 1)
        self.table_holder = Q.QVBoxLayout()
        layout.addLayout(self.table_holder, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 1)
        warning = Q.QLabel("\n".join(result["warnings"]))
        warning.setWordWrap(True)
        layout.addWidget(warning)
        self.message = Q.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = Q.QHBoxLayout()
        layout.addLayout(actions)
        for title, slot in [
            ("Review level mass", self.open_mass),
            ("Review level mode shapes", self.open_shapes),
            ("Export checked study CSV", self.export_csv),
            ("Close", self.reject),
        ]:
            b = Q.QPushButton(title)
            b.clicked.connect(slot)
            actions.addWidget(b)
        self.transition.currentIndexChanged.connect(self.show_transition)
        self.show_transition()

    def show_transition(self, *_):
        t = self.loaded["results"]["transitions"][self.transition.currentIndex()]
        if self.table_holder.count():
            self.table_holder.takeAt(0).widget().deleteLater()
        self.table = _table(
            [
                "Track",
                "Kind",
                "Previous modes",
                "Current modes",
                "Min correlation",
                "Frequency change [%]",
                "Mass fraction change [pp]",
                "Changes within limits",
            ],
            [
                [
                    g["track"],
                    g["kind"],
                    str(g["previous_modes"]),
                    str(g["current_modes"]),
                    g["minimum_correlation"],
                    100 * g["frequency_relative_change"],
                    100 * g["effective_fraction_absolute_change"],
                    g["within_tolerance"],
                ]
                for g in t["groups"]
            ],
        )
        self.table_holder.addWidget(self.table)
        self.table.currentCellChanged.connect(self.show_group)
        if t["groups"]:
            self.table.setCurrentCell(0, 0)
        else:
            self.show_group(-1)

    def show_group(self, index, *_):
        t = self.loaded["results"]["transitions"][self.transition.currentIndex()]
        r = self.loaded["request"]
        selected = ""
        if 0 <= index < len(t["groups"]):
            group = t["groups"][index]
            selected = "\nPrevious frequencies [Hz]: " + ", ".join(
                f"{f:.9g}" for f in group["previous_frequency_hz"]
            )
            selected += "\nCurrent frequencies [Hz]: " + ", ".join(
                f"{f:.9g}" for f in group["current_frequency_hz"]
            )
            selected += (
                "\nCombined effective mass XYZ [% of free-DOF reference]: "
                + ", ".join(f"{100 * f:.7g}" for f in group["effective_fraction_xyz"])
            )
        self.detail.setPlainText(
            f"{t['reason']}\nTracking resolved: {t['tracking_resolved']} | More elements: {t['resolution_increased']}\n"
            f"Assignment margin: {t['assignment_margin']:.8g} (minimum {r.assignment_margin_minimum:g})\n"
            f"Tracking {r.modes} modes with {r.guard_modes} guard modes. Cluster gap: {100 * r.cluster_relative_gap:g}%; minimum correlation: {r.minimum_correlation:g}.\n"
            f"Change limits: frequency {100 * r.frequency_tolerance_relative:g}%; mass fraction {100 * r.mass_fraction_tolerance_absolute:g} percentage points (pp)."
            + selected
        )

    def checked_child(self):
        checked = read_modal_study(
            self.loaded["directory"], expected_report=self.loaded["report"]
        )
        row = checked["results"]["levels"][self.level.currentIndex()]
        return read_eigen_run(checked["directory"] / row["run_directory"])

    def open_mass(self):
        try:
            ModalParticipationDialog(self.checked_child(), self).exec()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL modal child refused", str(exc))

    def open_shapes(self):
        try:
            from .solid_qt_ui import SolidWorkbench

            loaded = self.checked_child()
            window = SolidWorkbench()
            window.setParent(self, QtCore.Qt.WindowType.Window)
            window.load_eigen_review(loaded)
            self.child_windows.append(window)
            window.show()
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL modal child refused", str(exc))

    def export_csv(self):
        target = Q.QFileDialog.getExistingDirectory(
            self, "CSV outside immutable modal study"
        )
        if not target:
            return
        try:
            output = export_modal_study_csv(
                self.loaded["directory"], target, expected_report=self.loaded["report"]
            )
            self.message.setText("Checked modal study CSV exported to " + str(output))
        except Exception as exc:
            Q.QMessageBox.critical(self, "ANVIL study export refused", str(exc))

    def done(self, result):
        for window in self.child_windows:
            window.close()
        super().done(result)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(
        description="Review checked modal participation or a modal mesh study"
    )
    parser.add_argument("directory")
    parser.add_argument("--study", action="store_true")
    args = parser.parse_args(argv)
    loaded = (
        read_modal_study(args.directory)
        if args.study
        else read_eigen_run(args.directory)
    )
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = (ModalStudyDialog if args.study else ModalParticipationDialog)(loaded)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
