"""Author, execute and inspect bounded native contact sensitivity studies."""

import argparse
import json
import os
from pathlib import Path
from queue import Queue, Empty
from threading import Event, Thread
from PySide6 import QtCore, QtWidgets as Q
from .contact_studies import ContactStudy, ContactStudyReview, run_contact_study
from .beam_archives import _bytes
from .io import case_digest


def study_worker(queue, plan, root, executable, cancel):
    try:
        path = run_contact_study(plan, root, executable=executable, cancel_event=cancel)
        review = ContactStudyReview(path)
        if case_digest(review.loaded["request"]) != case_digest(plan):
            raise ValueError("Completed contact study differs from the submitted plan.")
        queue.put((review, None))
    except Exception as exc:
        queue.put((None, str(exc)))


class ContactStudyDialog(Q.QDialog):
    def __init__(self, parent=None, *, archive=None):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | Contact mesh and penalty studies")
        self.resize(1180, 860)
        self.review = None
        self.thread = None
        self.messages = Queue()
        self.cancel_event = Event()
        layout = Q.QVBoxLayout(self)
        self.tabs = Q.QTabWidget()
        layout.addWidget(self.tabs)
        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        self.plan_text = Q.QPlainTextEdit(ContactStudy().model_dump_json(indent=2))
        form.addRow("Study plan (SI units)", self.plan_text)
        self.executable = Q.QLineEdit(os.environ.get("ANVIL_CALCULIX_EXECUTABLE", ""))
        form.addRow("CalculiX 2.23 executable", self.executable)
        browse = Q.QPushButton("Choose CalculiX…")
        browse.clicked.connect(self.choose_solver)
        form.addRow(browse)
        self.output = Q.QLineEdit(str(Path("runs").resolve()))
        form.addRow("Output directory", self.output)
        self.solve_button = Q.QPushButton(
            "Run mesh and penalty study (five native solves)"
        )
        self.solve_button.clicked.connect(self.solve)
        form.addRow(self.solve_button)
        self.cancel_button = Q.QPushButton("Cancel active study")
        self.cancel_button.clicked.connect(self.cancel_event.set)
        self.cancel_button.setEnabled(False)
        form.addRow(self.cancel_button)
        scope = Q.QLabel(
            "Three decreasing mesh sizes at fixed penalty stiffness; then three increasing penalties on the finest mesh. The middle penalty reuses its mesh-series result. Nonzero Poisson ratio (0–0.35) requires equal Young moduli. Criteria measure this uniform-pressure case only; they do not establish general contact mesh independence."
        )
        scope.setWordWrap(True)
        form.addRow(scope)
        self.tabs.addTab(setup, "Study setup")
        page = Q.QWidget()
        results_layout = Q.QVBoxLayout(page)
        self.table = Q.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            [
                "Series / level",
                "Elements",
                "Penalty [Pa/m]",
                "Max target force [N]",
                "Peak penetration [m]",
                "Left / right median face area [m²]",
                "Hard-contact force deficit",
            ]
        )
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            Q.QAbstractItemView.SelectionBehavior.SelectRows
        )
        results_layout.addWidget(self.table)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        results_layout.addWidget(self.detail)
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self.figure = Figure(figsize=(9, 3))
        self.canvas = FigureCanvasQTAgg(self.figure)
        results_layout.addWidget(self.canvas, 2)
        self.review_button = Q.QPushButton("Review selected checked contact cycle")
        self.review_button.clicked.connect(self.child)
        self.review_button.setEnabled(False)
        results_layout.addWidget(self.review_button)
        self.csv_button = Q.QPushButton("Export checked study CSV")
        self.csv_button.clicked.connect(self.csv)
        self.csv_button.setEnabled(False)
        results_layout.addWidget(self.csv_button)
        self.tabs.addTab(page, "Checked comparisons")
        self.status = Q.QLabel("Open a study archive or run a new plan.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bar = Q.QHBoxLayout()
        layout.addLayout(bar)
        for title, slot in [
            ("Open checked study", self.open_archive),
            ("Load plan", self.load_plan),
            ("Save plan", self.save_plan),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(title)
            button.clicked.connect(slot)
            bar.addWidget(button)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.poll)
        if archive:
            self.load_review(ContactStudyReview(archive))

    def error(self, error):
        self.status.setText(str(error))
        Q.QMessageBox.warning(self, "ANVIL contact study", str(error))

    def plan(self):
        return ContactStudy.model_validate_json(self.plan_text.toPlainText())

    def choose_solver(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, "CalculiX 2.23 executable")
        if path:
            self.executable.setText(path)

    def solve(self):
        if self.thread and self.thread.is_alive():
            return
        try:
            plan = self.plan()
            if not self.executable.text().strip():
                raise ValueError("Choose the CalculiX 2.23 executable.")
        except Exception as exc:
            self.error(exc)
            return
        self.review = None
        self.table.setRowCount(0)
        self.detail.clear()
        self.figure.clear()
        self.canvas.draw()
        self.review_button.setEnabled(False)
        self.csv_button.setEnabled(False)
        self.solve_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_event.clear()
        self.status.setText(
            "Meshing and solving five native cases; cancellation retains incomplete evidence."
        )
        self.thread = Thread(
            target=study_worker,
            args=(
                self.messages,
                plan,
                Path(self.output.text()),
                self.executable.text(),
                self.cancel_event,
            ),
            daemon=True,
        )
        self.thread.start()
        self.timer.start()

    def poll(self):
        try:
            review, error = self.messages.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.solve_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if error:
            self.error(error)
        else:
            self.load_review(review)

    def load_review(self, review):
        self.review = review
        result = review.loaded["results"]
        self.plan_text.setPlainText(review.loaded["request"].model_dump_json(indent=2))
        self.table.setRowCount(6)
        for i, (series, row) in enumerate(
            (s, r) for s in ("mesh", "penalty") for r in result[s]
        ):
            values = [
                f"{series} {row['level']}",
                row["elements"],
                f"{row['penalty_pa_per_m']:.6g}",
                f"{max(s['force_n'] for s in row['samples']):.8g}",
                f"{max(max(-s['gap_m'], 0) for s in row['samples']):.8g}",
                " / ".join(f"{a:.5g}" for a in row["interface_median_areas_m2"]),
                f"{row['hard_contact_force_deficit_fraction']:.6g}"
                if series == "penalty"
                else "—",
            ]
            for j, value in enumerate(values):
                self.table.setItem(i, j, Q.QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        self.table.selectRow(5)
        p = review.loaded["request"]
        self.detail.setPlainText(
            f"Mesh criteria met: {result['mesh_criteria_met']}; realized refinement: {result['refinement_realized']}\n"
            f"Finest mesh pair changes (limit {p.mesh_relative_limit:g}):\n"
            + json.dumps(result["mesh_changes"][-1], indent=2)
            + "\n"
            f"Penalty criteria met: {result['penalty_criteria_met']}; limit {p.penalty_relative_limit:g}\n"
            f"Highest penalty penetration / overclosure: {result['penalty'][-1]['measured_penetration_fraction']:.8g}\n"
            f"Highest penalty hard-contact force deficit: {result['penalty'][-1]['hard_contact_force_deficit_fraction']:.8g}\n"
            "Changes are normalized by fixed peak scales over the requested history.\n"
            + result["scope"]
        )
        self.figure.clear()
        for pos, series in enumerate(("mesh", "penalty"), 1):
            ax = self.figure.add_subplot(1, 2, pos)
            for row in result[series]:
                ax.plot(
                    [s["approach_m"] * 1e6 for s in row["samples"]],
                    [s["force_n"] for s in row["samples"]],
                    "o-",
                    label=f"Level {row['level']}",
                )
            ax.set_title(f"{series.title()} study — target endpoints")
            ax.set_xlabel("Approach [µm]")
            ax.set_ylabel("Compression force [N]")
            ax.grid()
            ax.legend()
        self.figure.tight_layout()
        self.canvas.draw()
        self.review_button.setEnabled(True)
        self.csv_button.setEnabled(True)
        self.tabs.setCurrentIndex(1)
        self.status.setText(
            f"{review.loaded['report']['status']} | Every child replayed from native output. {review.loaded['directory']}"
        )

    def child(self):
        try:
            index = self.table.currentRow()
            if index < 0:
                raise ValueError("Select a study row.")
            path = self.review.child("mesh" if index < 3 else "penalty", index % 3)
            from .contact_ui import ContactDialog

            ContactDialog(self, archive=path).exec()
        except Exception as exc:
            self.error(exc)

    def csv(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "New contact study CSV", "", "CSV (*.csv)"
        )
        if path:
            try:
                self.review.export_csv(path)
            except Exception as exc:
                self.error(exc)

    def open_archive(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Checked contact study")
        if path:
            try:
                self.load_review(ContactStudyReview(path))
            except Exception as exc:
                self.error(exc)

    def load_plan(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Contact study plan", "", "JSON (*.json)"
        )
        if path:
            try:
                plan = ContactStudy.model_validate_json(_bytes(Path(path)))
                self.plan_text.setPlainText(plan.model_dump_json(indent=2))
            except Exception as exc:
                self.error(exc)

    def save_plan(self):
        try:
            plan = self.plan()
            path, _ = Q.QFileDialog.getSaveFileName(
                self, "New contact study plan", "", "JSON (*.json)"
            )
            if path:
                with Path(path).open("x", encoding="utf-8") as f:
                    f.write(plan.model_dump_json(indent=2) + "\n")
        except Exception as exc:
            self.error(exc)

    def reject(self):
        if self.thread and self.thread.is_alive():
            self.cancel_event.set()
            self.status.setText(
                "Cancelling; wait for the retained evidence path before closing."
            )
            return
        self.timer.stop()
        super().reject()

    def closeEvent(self, event):
        if self.thread and self.thread.is_alive():
            self.reject()
            event.ignore()
        else:
            self.timer.stop()
            event.accept()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?")
    args = parser.parse_args(argv)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = ContactStudyDialog(archive=args.archive)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
