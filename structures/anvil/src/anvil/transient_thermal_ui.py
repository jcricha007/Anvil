"""Transient request authoring, cancellable native solves, time/energy review."""

import argparse
import json
import os
from pathlib import Path
from queue import Queue, Empty
from threading import Event, Thread
from PySide6 import QtCore, QtWidgets as Q
from .beam_archives import _bytes
from .io import case_digest
from .transient_thermal import TransientThermalCase
from .transient_thermal_meshing import (
    TransientBarRequest,
    default_transient_bar,
    run_transient_bar,
)
from .transient_thermal_native import solve_transient_thermal
from .transient_thermal_studies import (
    TransientThermalStudy,
    run_timestep_study,
    read_timestep_study,
    export_timestep_csv,
)
from .transient_thermal_review import TransientThermalReview
from .assembly_review_ui import populate


def parse_request(text):
    data = json.loads(text)
    cls = {
        "transient_thermal_bar": TransientBarRequest,
        "transient_thermal_solid": TransientThermalCase,
        "transient_thermal_timestep_study": TransientThermalStudy,
    }.get(data.get("kind"))
    if cls is None:
        raise ValueError(
            "Choose a transient bar, prepared solid, or timestep-study request."
        )
    return cls.model_validate(data)


def transient_worker(messages, request, root, executable, cancel):
    try:
        if isinstance(request, TransientThermalStudy):
            path = run_timestep_study(
                request, root, executable=executable, cancel_event=cancel
            )
            loaded = read_timestep_study(path)
            actual = loaded["request"]
        else:
            path = (
                run_transient_bar
                if isinstance(request, TransientBarRequest)
                else solve_transient_thermal
            )(request, root, executable=executable, cancel_event=cancel)
            loaded = TransientThermalReview(path)
            if isinstance(request, TransientBarRequest):
                from .transient_thermal_meshing import validate_transient_bar_case

                validate_transient_bar_case(request, loaded._case)
                actual = request
            else:
                actual = loaded._case
        if cancel.is_set():
            raise ValueError(
                "Transient job cancelled; incomplete evidence is retained."
            )
        if case_digest(actual) != case_digest(request):
            raise ValueError(
                "Completed request differs from the submitted transient job."
            )
        messages.put((loaded, None))
    except Exception as exc:
        messages.put((None, str(exc)))


class TransientThermalDialog(Q.QDialog):
    def __init__(self, parent=None, *, archive=None, study=False):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | Transient thermal histories")
        self.resize(1200, 880)
        self.review, self.study, self.spatial, self.thread = None, None, None, None
        self.messages, self.cancel = Queue(), Event()
        layout = Q.QVBoxLayout(self)
        self.tabs = Q.QTabWidget()
        layout.addWidget(self.tabs, 1)
        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        self.plan_text = Q.QPlainTextEdit(
            (
                TransientThermalStudy() if study else default_transient_bar()
            ).model_dump_json(indent=2)
        )
        form.addRow("Request (SI units; temperature in Kelvin)", self.plan_text)
        self.executable = Q.QLineEdit(os.environ.get("ANVIL_ELMER_EXECUTABLE", ""))
        form.addRow("ElmerSolver 26.2", self.executable)
        browse = Q.QPushButton("Choose ElmerSolver…")
        browse.clicked.connect(self.choose_solver)
        form.addRow(browse)
        self.output = Q.QLineEdit(str(Path("runs").resolve()))
        form.addRow("Output directory", self.output)
        self.run_button = Q.QPushButton("Run transient request")
        self.run_button.clicked.connect(self.solve)
        form.addRow(self.run_button)
        self.cancel_button = Q.QPushButton("Cancel active job")
        self.cancel_button.clicked.connect(self.cancel.set)
        self.cancel_button.setEnabled(False)
        form.addRow(self.cancel_button)
        scope = Q.QLabel(
            "Constant material properties, perfect thermal interfaces and backward Euler. Histories are piecewise linear; loads are evaluated at step ends. A timestep study compares 1×, 2× and 4× subdivisions on one identical mesh."
        )
        scope.setWordWrap(True)
        form.addRow(scope)
        self.tabs.addTab(setup, "Request")
        results = Q.QWidget()
        rl = Q.QVBoxLayout(results)
        self.identity = Q.QLabel("No checked result loaded.")
        self.identity.setWordWrap(True)
        rl.addWidget(self.identity)
        self.table = Q.QTableWidget()
        self.table.setMaximumHeight(170)
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            Q.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.currentCellChanged.connect(self.select_row)
        rl.addWidget(self.table)
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self.figure = Figure(figsize=(10, 3))
        self.canvas = FigureCanvasQTAgg(self.figure)
        rl.addWidget(self.canvas, 2)
        self.body_table = Q.QTableWidget()
        self.body_table.setMaximumHeight(145)
        rl.addWidget(self.body_table)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(110)
        rl.addWidget(self.detail)
        buttons = Q.QHBoxLayout()
        rl.addLayout(buttons)
        self.spatial_button = Q.QPushButton("Open selected time in 3D")
        self.spatial_button.clicked.connect(self.open_spatial)
        buttons.addWidget(self.spatial_button)
        self.child_button = Q.QPushButton("Review selected study history")
        self.child_button.clicked.connect(self.open_child)
        buttons.addWidget(self.child_button)
        self.csv_button = Q.QPushButton("Export checked CSV")
        self.csv_button.clicked.connect(self.csv)
        buttons.addWidget(self.csv_button)
        self.vtu_button = Q.QPushButton("Export selected time VTU")
        self.vtu_button.clicked.connect(self.vtu)
        buttons.addWidget(self.vtu_button)
        self.tabs.addTab(results, "Checked histories")
        self.spatial_page = Q.QWidget()
        self.spatial_layout = Q.QVBoxLayout(self.spatial_page)
        self.time_label = Q.QLabel("Choose a completed time in Checked histories.")
        self.spatial_layout.addWidget(self.time_label)
        self.tabs.addTab(self.spatial_page, "Spatial results")
        bar = Q.QHBoxLayout()
        layout.addLayout(bar)
        for label, slot in [
            ("Load request", self.load_plan),
            ("Save request", self.save_plan),
            ("Open checked archive", self.open_archive),
            ("Close", self.reject),
        ]:
            b = Q.QPushButton(label)
            b.clicked.connect(slot)
            bar.addWidget(b)
        self.status = Q.QLabel(
            "Ready. Each completed step must pass native replay and heat-storage checks."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.poll)
        self.clear_review()
        if archive:
            self.load_archive(archive)

    def error(self, error):
        self.status.setText(str(error))
        Q.QMessageBox.warning(self, "ANVIL transient thermal", str(error))

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def clear_review(self):
        self.review, self.study = None, None
        if self.spatial is not None:
            self.spatial.close()
            self.spatial.deleteLater()
            self.spatial = None
        self.table.setRowCount(0)
        self.body_table.setRowCount(0)
        self.body_table.hide()
        self.detail.clear()
        self.figure.clear()
        self.canvas.draw()
        self.identity.setText("No checked result loaded.")
        self.time_label.setText("Choose a completed time in Checked histories.")
        for b in (
            self.spatial_button,
            self.child_button,
            self.csv_button,
            self.vtu_button,
        ):
            b.setEnabled(False)

    def choose_solver(self):
        p, _ = Q.QFileDialog.getOpenFileName(self, "ElmerSolver 26.2 executable")
        if p:
            self.executable.setText(p)

    def solve(self):
        if self.busy():
            return
        try:
            request = parse_request(self.plan_text.toPlainText())
            if not self.executable.text().strip():
                raise ValueError("Choose ElmerSolver 26.2.")
        except Exception as exc:
            self.error(exc)
            return
        self.clear_review()
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.plan_text.setEnabled(False)
        self.cancel.clear()
        self.status.setText(
            "Running native thermal history; each time and local/global heat budget is checked."
        )
        self.thread = Thread(
            target=transient_worker,
            args=(
                self.messages,
                request,
                Path(self.output.text()),
                self.executable.text(),
                self.cancel,
            ),
            daemon=True,
        )
        self.thread.start()
        self.timer.start()

    def poll(self):
        try:
            result, error = self.messages.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.plan_text.setEnabled(True)
        if error:
            self.error(error)
        elif self.cancel.is_set():
            self.status.setText("Cancelled; no completed review loaded.")
        else:
            self.load_review(result)

    def load_review(self, result):
        self.clear_review()
        if isinstance(result, TransientThermalReview):
            self.review = result
            rows = [
                dict(
                    step=s["step"],
                    time_s=s["time_s"],
                    minimum_k=min(s["temperature_k"]),
                    maximum_k=max(s["temperature_k"]),
                    energy_j=s["stored_energy_change_j"],
                    heat_j=s["integrated_heat_into_solid_j"],
                )
                for s in result.steps
            ]
            populate(
                self.table,
                rows,
                [
                    ("step", "Step"),
                    ("time_s", "Time [s]"),
                    ("minimum_k", "Nodal min [K]"),
                    ("maximum_k", "Nodal max [K]"),
                    ("energy_j", "Stored energy change [J]"),
                    ("heat_j", "Integrated net heat [J]"),
                ],
            )
            axes = self.figure.subplots(1, 2)
            times = [0] + [r["time_s"] for r in rows]
            initial = result._case.initial_temperature_k
            axes[0].plot(
                times, [initial] + [r["minimum_k"] for r in rows], label="Nodal minimum"
            )
            axes[0].plot(
                times, [initial] + [r["maximum_k"] for r in rows], label="Nodal maximum"
            )
            axes[0].set(xlabel="Time [s]", ylabel="Temperature [K]")
            axes[1].plot(
                times, [0] + [r["energy_j"] for r in rows], label="Stored energy change"
            )
            axes[1].plot(
                times,
                [0] + [r["heat_j"] for r in rows],
                "--",
                label="Integrated net heat",
            )
            axes[1].set(xlabel="Time [s]", ylabel="Energy [J]")
            for ax in axes:
                ax.legend()
                ax.grid(alpha=0.2)
            self.spatial_button.setEnabled(True)
            self.vtu_button.setEnabled(True)
            self.identity.setText(
                f"Checked archive: {result.directory}\nRequest SHA-256: {result.request_sha256}"
            )
            self.status.setText(
                "Every native timestep replayed; local heat storage and body/interface energy balances passed."
            )
        else:
            self.study = result
            r = result["result"]
            populate(
                self.table,
                r["rows"],
                [
                    ("factor", "Subdivision"),
                    ("steps", "Steps"),
                    ("max_dt_s", "Max Δt [s]"),
                    ("peak_temperature_k", "Peak nodal [K]"),
                    ("final_energy_change_j", "Final stored energy change [J]"),
                ],
            )
            axes = self.figure.subplots(1, 2)
            dt = [x["max_dt_s"] for x in r["rows"]]
            axes[0].plot(dt, [x["peak_temperature_k"] for x in r["rows"]], "o-")
            axes[0].set(xlabel="Max timestep [s]", ylabel="Peak temperature [K]")
            axes[1].plot(dt, [x["final_energy_change_j"] for x in r["rows"]], "o-")
            axes[1].set(xlabel="Max timestep [s]", ylabel="Final energy change [J]")
            self.child_button.setEnabled(True)
            self.identity.setText(
                f"Checked study: {result['directory']}\nStatus: {result['report']['status']}"
            )
            self.status.setText(result["report"]["status"] + " | " + r["scope"])
        self.csv_button.setEnabled(True)
        self.figure.tight_layout()
        self.canvas.draw()
        self.table.setCurrentCell(0, 0)
        self.tabs.setCurrentIndex(1)

    def select_row(self, *_):
        row = self.table.currentRow()
        if row < 0:
            return
        if self.review:
            s = self.review.steps[row]
            self.body_table.show()
            populate(
                self.body_table,
                [
                    dict(
                        b,
                        exterior_heat_w=b["natural_boundary_heat_into_body_w"]
                        + b["prescribed_temperature_heat_into_body_w"],
                    )
                    for b in s["bodies"]
                ],
                [
                    ("name", "Body"),
                    ("stored_energy_change_j", "Stored ΔE [J]"),
                    ("generated_heat_w", "Generated [W]"),
                    ("exterior_heat_w", "Exterior in [W]"),
                    ("interface_heat_into_body_w", "Interface in [W]"),
                    ("stored_heat_rate_w", "Storage rate [W]"),
                    ("heat_balance_error_w", "Imbalance [W]"),
                ],
            )
            checks, limits = s["checks"], s["check_limits"]
            self.detail.setPlainText(
                f"At {s['time_s']:.9g} s | positive heat enters the named body. Energy is relative to the uniform initial temperature.\n"
                f"Largest free-node heat residual: {checks['free_heat_residual_w']:.6g} W / allowed {limits['free_heat_residual_w']:.6g} W. "
                f"Integrated global energy error: {checks['integrated_energy_error_j']:.6g} J / allowed {limits['integrated_energy_error_j']:.6g} J.\n"
                f"Largest check error / limit: {max(checks[k] / limits[k] for k in checks):.6g}. "
                "Perfect thermal contact; constant properties; no radiation, phase change or thermal contact resistance."
            )
            self.time_label.setText(
                f"Step {row + 1} | physical time {s['time_s']:.9g} s | temperature in Kelvin"
            )
            if self.spatial:
                self.spatial.review = self.review.step(row + 1)
                self.spatial.data = self.spatial.review.spatial_data()
                self.spatial.redraw()
        elif self.study:
            r = self.study["result"]
            plan = self.study["request"]
            self.detail.setPlainText(
                "\n".join(
                    f"{a}× → {b}× subdivisions: maximum nodal change {change['max_nodal_temperature_change_k']:.6g} K; maximum energy change {100 * change['relative_energy_change']:.6g}%."
                    for a, b, change in zip((1, 2), (2, 4), r["changes"])
                )
                + f"\nFinal-pair limits: {plan.temperature_limit_k:g} K and {100 * plan.energy_relative_limit:g}%. Compared at every base time.\n"
                + r["scope"]
            )

    def open_spatial(self):
        if not self.review:
            return
        try:
            if self.spatial is None:
                from .thermal_solid_spatial_ui import ThermalSolidSpatialPanel

                self.spatial = ThermalSolidSpatialPanel(
                    self.review.step(self.table.currentRow() + 1), self
                )
                self.spatial_layout.addWidget(self.spatial, 1)
            self.tabs.setCurrentIndex(2)
        except Exception as exc:
            self.error(exc)

    def open_child(self):
        if self.study:
            row = self.study["result"]["rows"][self.table.currentRow()]
            TransientThermalDialog(
                self, archive=self.study["directory"] / row["run_directory"]
            ).exec()

    def csv(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self,
            "New checked CSV outside archive",
            "thermal-history.csv",
            "CSV (*.csv)",
        )
        if path:
            try:
                out = (
                    self.review.export_csv(path)
                    if self.review
                    else export_timestep_csv(
                        self.study["directory"],
                        path,
                        expected_report=self.study["report"],
                    )
                )
                self.status.setText(str(out))
            except Exception as exc:
                self.error(exc)

    def vtu(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self,
            "New VTU for selected physical time",
            "thermal-time.vtu",
            "VTU (*.vtu)",
        )
        if path and self.review:
            try:
                self.status.setText(
                    str(self.review.export_vtu(path, self.table.currentRow() + 1))
                )
            except Exception as exc:
                self.error(exc)

    def load_archive(self, path):
        kind = json.loads(_bytes(Path(path) / "run.json", 1024 * 1024)).get("kind")
        self.load_review(
            read_timestep_study(path)
            if kind == "thermal_timestep_study_run"
            else TransientThermalReview(path)
        )

    def open_archive(self):
        if self.busy():
            return
        path = Q.QFileDialog.getExistingDirectory(
            self, "Open checked transient run or timestep study"
        )
        if path:
            try:
                self.load_archive(path)
            except Exception as exc:
                self.clear_review()
                self.error(exc)

    def load_plan(self):
        if self.busy():
            return
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Load transient request", "", "JSON (*.json)"
        )
        if path:
            try:
                self.plan_text.setPlainText(
                    parse_request(_bytes(Path(path)).decode("utf-8")).model_dump_json(
                        indent=2
                    )
                )
            except Exception as exc:
                self.error(exc)

    def save_plan(self):
        try:
            request = parse_request(self.plan_text.toPlainText())
        except Exception as exc:
            self.error(exc)
            return
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "Save transient request", "transient-thermal.json", "JSON (*.json)"
        )
        if path:
            try:
                Path(path).write_text(
                    request.model_dump_json(indent=2) + "\n", encoding="utf-8"
                )
            except Exception as exc:
                self.error(exc)

    def done(self, result):
        if self.busy():
            self.cancel.set()
            self.status.setText("Cancelling the native job; close after it stops.")
            return
        if self.spatial:
            self.spatial.close()
        super().done(result)


def main(argv=None):
    p = argparse.ArgumentParser(
        description="ANVIL transient thermal history and timestep studies"
    )
    p.add_argument("directory", nargs="?")
    p.add_argument("--study", action="store_true")
    args = p.parse_args(argv)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = TransientThermalDialog(archive=args.directory, study=args.study)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
