"""Physical-time forced-response review, authoring and cancellable native jobs."""

import argparse
import json
import os
from pathlib import Path
from queue import Queue, Empty
from threading import Event, Thread
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from .beam_archives import _bytes
from .io import case_digest
from .assembly_review_ui import populate as populate_records
from .forced_dynamics import ForcedDynamicsRequest, default_forced_request
from .forced_dynamics_native import solve_forced_dynamics
from .forced_dynamics_archives import (
    read_forced_run,
    export_forced_csv,
    export_forced_vtu,
)
from .forced_dynamics_studies import (
    ForcedModeStudy,
    run_forced_mode_study,
    read_forced_mode_study,
    export_forced_mode_csv,
)

from .forced_time_reports import export_forced_time_report, pair_details
from .forced_time_studies import (ForcedTimeStudy, default_forced_time_study, run_forced_time_study, read_forced_time_study, export_forced_time_csv)


def populate(table, labels, rows):
    populate_records(
        table, [dict(enumerate(row)) for row in rows], list(enumerate(labels))
    )


def parse_request(text):
    data = json.loads(text)
    cls = {
        "forced_dynamics": ForcedDynamicsRequest,
        "forced_mode_study": ForcedModeStudy,
        "forced_time_study": ForcedTimeStudy,
    }.get(data.get("kind") if isinstance(data, dict) else None)
    if cls is None:
        raise ValueError("Choose a forced-response, mode-count or time-resolution study request.")
    return cls.model_validate(data)


def forced_worker(queue, request, output, executable, cancel):
    try:
        solve, read = (
            (run_forced_time_study, read_forced_time_study)
            if isinstance(request, ForcedTimeStudy)
            else (run_forced_mode_study, read_forced_mode_study)
            if isinstance(request, ForcedModeStudy)
            else (solve_forced_dynamics, read_forced_run)
        )
        path = solve(request, output, executable=executable, cancel_event=cancel)
        loaded = read(path)
        if cancel.is_set():
            raise ValueError("Forced-response job cancelled; diagnostics retained.")
        if case_digest(loaded["request"]) != case_digest(request):
            raise ValueError(
                "Completed request differs from the submitted forced-response job."
            )
        queue.put((loaded, None))
    except Exception as exc:
        queue.put((None, str(exc)))


class ForcedSpatialPanel(Q.QWidget):
    def __init__(self, loaded, step, parent=None):
        super().__init__(parent)
        from pyvistaqt import QtInteractor

        self.loaded, self.step, self.drawn, self.closed = loaded, step, False, False
        layout = Q.QVBoxLayout(self)
        bar = Q.QHBoxLayout()
        layout.addLayout(bar)
        self.field = Q.QComboBox()
        for label, key in [
            ("Displacement magnitude [m]", "displacement_magnitude_m"),
            ("Uz [m]", "uz_m"),
            ("Speed [m/s]", "speed_m_s"),
            ("Native IP von Mises [Pa]", "ip_von_mises_pa"),
        ]:
            self.field.addItem(label, key)
        bar.addWidget(self.field)
        bar.addWidget(Q.QLabel("Display deformation scale"))
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 1e6)
        self.scale.setDecimals(2)
        self.scale.setValue(1)
        bar.addWidget(self.scale)
        self.notice = Q.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        layout.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#10212c")
        probes = Q.QHBoxLayout()
        layout.addLayout(probes)
        self.element = Q.QSpinBox()
        self.element.setRange(0, len(loaded["case"].mesh.tetrahedra) - 1)
        self.gauss = Q.QSpinBox()
        self.gauss.setRange(1, 4)
        probes.addWidget(Q.QLabel("Element (zero-based)"))
        probes.addWidget(self.element)
        probes.addWidget(Q.QLabel("Gauss point (one-based)"))
        probes.addWidget(self.gauss)
        self.probe = Q.QPlainTextEdit()
        self.probe.setReadOnly(True)
        self.probe.setMaximumHeight(100)
        layout.addWidget(self.probe)
        self.field.currentIndexChanged.connect(self.redraw)
        self.scale.valueChanged.connect(self.redraw)
        self.element.valueChanged.connect(self.show_probe)
        self.gauss.valueChanged.connect(self.show_probe)
        try:
            self.redraw()
        except Exception:
            self.plotter.close()
            self.closed = True
            raise

    def set_step(self, step):
        self.step = step
        self.redraw()

    def redraw(self, *_):
        if self.closed:
            return
        import pyvista as pv
        from .solid_viewer import solid_grid
        from .solids import GAUSS, shape

        c = self.loaded["case"]
        f = self.loaded["result"]["frames"][self.step - 1]
        x, t, u = (
            np.asarray(c.mesh.nodes),
            np.asarray(c.mesh.tetrahedra),
            np.asarray(f["displacement_m"]),
        )
        grid = solid_grid(c)
        grid.points = x + self.scale.value() * u
        grid["displacement_magnitude_m"] = np.linalg.norm(u, axis=1)
        grid["uz_m"] = u[:, 2]
        grid["speed_m_s"] = np.linalg.norm(f["velocity_m_s"], axis=1)
        shapes = np.array([shape(l)[0] for l in GAUSS])
        self.ip_reference = np.einsum("qn,eni->eqi", shapes, x[t])
        self.ip_u = np.einsum("qn,eni->eqi", shapes, u[t])
        self.ip_display = self.ip_reference + self.scale.value() * self.ip_u
        samples = pv.PolyData(self.ip_display.reshape(-1, 3))
        samples["ip_von_mises_pa"] = np.asarray(f["ip_von_mises_pa"]).ravel()
        camera = self.plotter.camera_position if self.drawn else None
        self.plotter.clear()
        self.plotter.add_axes()
        key = self.field.currentData()
        if key.startswith("ip_"):
            self.plotter.add_mesh(
                grid, style="wireframe", color="#a0b2bf", opacity=0.2, name="geometry"
            )
            self.plotter.add_mesh(
                samples,
                scalars=key,
                cmap="turbo",
                point_size=9,
                render_points_as_spheres=True,
                name="field",
            )
        else:
            self.plotter.add_mesh(
                grid, scalars=key, cmap="turbo", show_edges=True, name="field"
            )
        self.notice.setText(
            f"Physical time {f['time_s']:.9g} s | deformation display ×{self.scale.value():g}. Stress markers are native unsmoothed integration points. Colors rescale at each time."
        )
        if camera is None:
            self.plotter.view_isometric()
            self.plotter.reset_camera()
        else:
            self.plotter.camera_position = camera
        self.drawn = True
        self.show_probe()

    def show_probe(self, *_):
        if self.closed or not hasattr(self, "ip_display"):
            return
        f = self.loaded["result"]["frames"][self.step - 1]
        e, q = self.element.value(), self.gauss.value() - 1
        vector = lambda a: ", ".join(f"{v:.9g}" for v in a)
        self.probe.setPlainText(
            f"Physical time {f['time_s']:.9g} s | element {e}, IP {q + 1}\nReference XYZ [m]: {vector(self.ip_reference[e, q])}\nPhysical displacement [m]: {vector(self.ip_u[e, q])}\nNative stress [Pa] (xx, yy, zz, xy, yz, zx): {vector(f['ip_stress_pa'][e][q])}\nvon Mises [Pa]: {f['ip_von_mises_pa'][e][q]:.9g}"
        )
        self.plotter.add_points(
            np.array([self.ip_display[e, q]]),
            color="white",
            point_size=16,
            name="probe",
            show_scalar_bar=False,
        )
        self.plotter.render()

    def closeEvent(self, event):
        if not self.closed:
            self.closed = True
            self.plotter.close()
        super().closeEvent(event)


class ForcedDynamicsDialog(Q.QDialog):
    def __init__(self, parent=None, *, archive=None, study=False, time_study=False, request=None):
        super().__init__(parent)
        self.resize(1200, 880)
        self.setWindowTitle("ANVIL | Forced structural response")
        self.loaded = self.spatial = self.thread = None
        self.messages = Queue()
        self.cancel = Event()
        layout = Q.QVBoxLayout(self)
        self.tabs = Q.QTabWidget()
        layout.addWidget(self.tabs, 1)
        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        initial = request or default_forced_request()
        if time_study:
            initial = default_forced_time_study() if request is None else ForcedTimeStudy(response=initial)
        elif study:
            initial = ForcedModeStudy(response=initial)
        self.plan_text = Q.QPlainTextEdit(initial.model_dump_json(indent=2))
        form.addRow("Prepared solid and load history (m, N, Pa, s)", self.plan_text)
        self.executable = Q.QLineEdit(os.environ.get("ANVIL_CALCULIX_EXECUTABLE", ""))
        form.addRow("CalculiX 2.23", self.executable)
        choose = Q.QPushButton("Choose CalculiX…")
        choose.clicked.connect(self.choose_solver)
        form.addRow(choose)
        self.output = Q.QLineEdit(str(Path("runs").resolve()))
        form.addRow("Output directory", self.output)
        self.run_button = Q.QPushButton("Run prepared request")
        self.run_button.clicked.connect(self.solve)
        form.addRow(self.run_button)
        self.cancel_button = Q.QPushButton("Cancel active job")
        self.cancel_button.clicked.connect(self.cancel.set)
        self.cancel_button.setEnabled(False)
        form.addRow(self.cancel_button)
        note = Q.QLabel(
            "Initially resting, linear modal dynamics; fixed supports, one dead force pattern, piecewise-linear load factors and constant modal damping. Check mode-count sensitivity and sample spacing. No contact, plasticity, prestress or base motion."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.tabs.addTab(setup, "Request")
        result = Q.QWidget()
        rl = Q.QVBoxLayout(result)
        self.identity = Q.QLabel("No checked result loaded.")
        self.identity.setWordWrap(True)
        rl.addWidget(self.identity)
        self.table = Q.QTableWidget()
        self.table.setMaximumHeight(210)
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            Q.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.currentCellChanged.connect(self.select_row)
        rl.addWidget(self.table)
        probe = Q.QHBoxLayout()
        rl.addLayout(probe)
        probe.addWidget(Q.QLabel("History node (zero-based)"))
        self.node = Q.QSpinBox()
        self.node.valueChanged.connect(self.draw_history)
        probe.addWidget(self.node)
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self.figure = Figure(figsize=(10, 3))
        self.canvas = FigureCanvasQTAgg(self.figure)
        rl.addWidget(self.canvas, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(125)
        rl.addWidget(self.detail)
        bar = Q.QHBoxLayout()
        rl.addLayout(bar)
        self.spatial_button = Q.QPushButton("Open selected time in 3D")
        self.spatial_button.clicked.connect(self.open_spatial)
        bar.addWidget(self.spatial_button)
        self.child_button = Q.QPushButton("Review selected study history")
        self.child_button.clicked.connect(self.open_child)
        bar.addWidget(self.child_button)
        self.csv_button = Q.QPushButton("Export checked CSV")
        self.csv_button.clicked.connect(self.csv)
        bar.addWidget(self.csv_button)
        self.report_button = Q.QPushButton("Export checked Markdown report")
        self.report_button.clicked.connect(self.export_report)
        bar.addWidget(self.report_button)
        self.vtu_button = Q.QPushButton("Export selected time VTU")
        self.vtu_button.clicked.connect(self.vtu)
        bar.addWidget(self.vtu_button)
        self.tabs.addTab(result, "Checked histories")
        spatial_page = Q.QWidget()
        self.spatial_layout = Q.QVBoxLayout(spatial_page)
        self.tabs.addTab(spatial_page, "Spatial results")
        bottom = Q.QHBoxLayout()
        layout.addLayout(bottom)
        for text, slot in [
            ("Load request", self.load_plan),
            ("Save request", self.save_plan),
            ("Open checked archive", self.open_archive),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(text)
            button.clicked.connect(slot)
            bottom.addWidget(button)
        self.status = Q.QLabel(
            "Ready. Native modes and every physical-time frame are independently checked."
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.poll)
        self.plan_text.textChanged.connect(self.request_changed)
        self.clear_review()
        if archive:
            self.load_archive(archive)

    def error(self, e):
        self.status.setText(str(e))
        Q.QMessageBox.warning(self, "ANVIL forced response", str(e))

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def request_changed(self):
        if self.loaded is not None:
            self.clear_review()
            self.status.setText(
                "Request edited. Run the new request or reopen a checked archive."
            )

    def clear_review(self):
        self.loaded = None
        if self.spatial:
            self.spatial.close()
            self.spatial.deleteLater()
            self.spatial = None
        self.table.setRowCount(0)
        self.figure.clear()
        self.canvas.draw()
        self.detail.clear()
        self.identity.setText("No checked result loaded.")
        for b in [
            self.spatial_button,
            self.child_button,
            self.csv_button,
            self.report_button,
            self.vtu_button,
        ]:
            b.setEnabled(False)

    def choose_solver(self):
        p, _ = Q.QFileDialog.getOpenFileName(self, "CalculiX 2.23 executable")
        if p:
            self.executable.setText(p)

    def solve(self):
        if self.busy():
            return
        try:
            request = parse_request(self.plan_text.toPlainText())
            if not self.executable.text().strip():
                raise ValueError("Choose CalculiX 2.23.")
        except Exception as exc:
            self.error(exc)
            return
        self.clear_review()
        self.run_button.setEnabled(False)
        self.plan_text.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel.clear()
        self.status.setText(
            "Running native modes, matrices and forced response; diagnostics are retained."
        )
        self.thread = Thread(
            target=forced_worker,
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
            value, error = self.messages.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.run_button.setEnabled(True)
        self.plan_text.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if error:
            self.error(error)
        else:
            self.display(value)

    def load_archive(self, path):
        if self.busy():
            return
        self.clear_review()
        kind = json.loads(_bytes(Path(path) / "run.json"))["kind"]
        self.display(
            (
                read_forced_time_study
                if kind == "forced_time_study_run"
                else read_forced_mode_study
                if kind == "forced_mode_study_run"
                else read_forced_run
            )(path)
        )

    def display(self, loaded):
        self.clear_review()
        self.plan_text.setPlainText(loaded["request"].model_dump_json(indent=2))
        self.loaded = loaded
        study = isinstance(loaded["request"], (ForcedModeStudy, ForcedTimeStudy))
        self.identity.setText(
            f"Checked archive: {loaded['directory']}\nRequest SHA-256: {loaded['report']['request_sha256']}"
        )
        self.node.setEnabled(not study)
        self.spatial_button.setEnabled(not study)
        self.child_button.setEnabled(study)
        self.csv_button.setEnabled(True)
        self.report_button.setEnabled(isinstance(loaded["request"], ForcedTimeStudy))
        self.vtu_button.setEnabled(not study)
        if study:
            populate(
                self.table,
                ["Sample interval [s]" if isinstance(loaded["request"], ForcedTimeStudy) else "Modes", "Peak sampled |u| [m]", "Peak sampled IP von Mises [Pa]"],
                [
                    [
                        r["dt_s"] if isinstance(loaded["request"], ForcedTimeStudy) else r["modes"],
                        r["peak_sample_displacement_m"],
                        r["peak_sample_ip_von_mises_pa"],
                    ]
                    for r in loaded["result"]["rows"]
                ],
            )
            self.status.setText(
                ("Time-resolution study: " if isinstance(loaded["request"], ForcedTimeStudy) else "Mode-count study: ")
                + loaded["report"]["status"]
                + ". "
                + loaded["result"]["scope"]
            )
        else:
            frames = loaded["result"]["frames"]
            self.node.setRange(0, len(loaded["case"].mesh.nodes) - 1)
            history = np.array([f["displacement_m"] for f in frames])
            self.node.setValue(
                int(np.argmax(np.max(np.linalg.norm(history, axis=2), axis=0)))
            )
            populate(
                self.table,
                [
                    "Step",
                    "Time [s]",
                    "Load factor",
                    "Peak sampled |u| [m]",
                    "Kinetic [J]",
                    "Strain [J]",
                ],
                [
                    [
                        f["step"],
                        f["time_s"],
                        f["load_factor"],
                        np.linalg.norm(f["displacement_m"], axis=1).max(),
                        f["kinetic_energy_j"],
                        f["strain_energy_j"],
                    ]
                    for f in frames
                ],
            )
            self.status.setText(
                f"Native response checks passed | {loaded['result']['modes']} retained modes | {loaded['result']['samples_per_highest_mode_period']:.3g} samples per highest-mode period. Sampling and mode-count checks remain distinct."
            )
        self.table.setCurrentCell(0, 0)
        self.draw_history()
        self.tabs.setCurrentIndex(1)

    def draw_history(self, *_):
        if not self.loaded:
            return
        self.figure.clear()
        a, b = self.figure.subplots(1, 2)
        if isinstance(self.loaded["request"], (ForcedModeStudy, ForcedTimeStudy)):
            r = self.loaded["result"]
            time_study = isinstance(self.loaded["request"], ForcedTimeStudy)
            counts = [x["dt_s"] if time_study else x["modes"] for x in r["rows"]]
            xlabel = "Sample interval [s]" if time_study else "Retained modes"
            a.plot(counts, [x["peak_sample_displacement_m"] for x in r["rows"]], "o-")
            a.set(xlabel=xlabel, ylabel="Peak sampled |u| [m]")
            b.plot(counts, [x["peak_sample_ip_von_mises_pa"] for x in r["rows"]], "o-")
            b.set(xlabel=xlabel, ylabel="Peak sampled IP von Mises [Pa]")
        else:
            frames = self.loaded["result"]["frames"]
            times = [0] + [f["time_s"] for f in frames]
            u = np.array(
                [[0, 0, 0]] + [f["displacement_m"][self.node.value()] for f in frames]
            )
            for j, axis in enumerate("xyz"):
                a.plot(times, u[:, j], label="u" + axis)
            a.set(
                xlabel="Physical time [s]",
                ylabel=f"Node {self.node.value()} displacement [m]",
            )
            a.legend()
            for label, values in [
                (
                    "Mechanical + dissipated",
                    [
                        f["kinetic_energy_j"]
                        + f["strain_energy_j"]
                        + f["reference_damping_loss_j"]
                        for f in frames
                    ],
                ),
                (
                    "External work (reference)",
                    [f["reference_external_work_j"] for f in frames],
                ),
            ]:
                b.plot(times, [0] + values, label=label)
            b.set(xlabel="Physical time [s]", ylabel="Energy [J]")
            b.legend()
            for axis in (a, b):
                axis.ticklabel_format(axis="x", style="sci", scilimits=(-3, 3))
                axis.locator_params(axis="x", nbins=5)
        self.figure.tight_layout()
        self.canvas.draw()

    def select_row(self, *_):
        if not self.loaded or self.table.currentRow() < 0:
            return
        if isinstance(self.loaded["request"], ForcedTimeStudy):
            row = self.table.currentRow()
            changes = self.loaded["result"]["changes"]
            text = ("Baseline: select 2x or 4x to review its comparison with the preceding level."
                    if row == 0 else pair_details(changes[row - 1]))
            self.detail.setPlainText(text + "\n" + self.loaded["result"]["scope"])
        elif isinstance(self.loaded["request"], ForcedModeStudy):
            r = self.loaded["result"]
            p = self.loaded["request"]
            self.detail.setPlainText(
                "\n".join(
                    f"{a} → {b} modes: displacement change {100 * c['displacement_relative']:.6g}%; stress change {100 * c['stress_relative']:.6g}%."
                    for a, b, c in zip(p.mode_counts, p.mode_counts[1:], r["changes"])
                )
                + f"\nFinal-pair limits: {100 * p.displacement_relative_limit:g}% displacement, {100 * p.stress_relative_limit:g}% stress. {r['scope']}"
            )
        else:
            f = self.loaded["result"]["frames"][self.table.currentRow()]
            limits = self.loaded["result"]["check_limits"]
            self.detail.setPlainText(
                f"Physical time {f['time_s']:.9g} s | damping loss (reference) {f['reference_damping_loss_j']:.9g} J\nLargest check error / limit: {max(f['checks'][k] / v for k, v in limits.items()):.6g}\n"
                + " ".join(self.loaded["result"]["warnings"])
            )
            if self.spatial:
                self.spatial.set_step(self.table.currentRow() + 1)

    def open_spatial(self):
        if not self.loaded or isinstance(self.loaded["request"], (ForcedModeStudy, ForcedTimeStudy)):
            return
        try:
            if self.spatial is None:
                self.spatial = ForcedSpatialPanel(
                    self.loaded, self.table.currentRow() + 1, self
                )
                self.spatial_layout.addWidget(self.spatial, 1)
            self.tabs.setCurrentIndex(2)
        except Exception as exc:
            self.error(exc)

    def open_child(self):
        if self.loaded and isinstance(self.loaded["request"], (ForcedModeStudy, ForcedTimeStudy)):
            try:
                ForcedDynamicsDialog(
                    self,
                    archive=self.loaded["directory"]
                    / self.loaded["report"]["records"][self.table.currentRow()],
                ).exec()
            except Exception as exc:
                self.error(exc)

    def csv(self):
        if not self.loaded:
            return
        p, _ = Q.QFileDialog.getSaveFileName(
            self, "New checked CSV outside archive", "forced-history.csv", "CSV (*.csv)"
        )
        if p:
            try:
                export = (
                    export_forced_time_csv
                    if isinstance(self.loaded["request"], ForcedTimeStudy)
                    else export_forced_mode_csv
                    if isinstance(self.loaded["request"], ForcedModeStudy)
                    else export_forced_csv
                )
                export(
                    self.loaded["directory"], p, expected_report=self.loaded["report"]
                )
                self.status.setText("Exported " + p)
            except Exception as exc:
                self.error(exc)

    def export_report(self):
        if not self.loaded or not isinstance(self.loaded["request"], ForcedTimeStudy):
            return
        p, _ = Q.QFileDialog.getSaveFileName(
            self, "New checked report outside archive", "time-study.md", "Markdown (*.md)"
        )
        if p:
            try:
                export_forced_time_report(
                    self.loaded["directory"], p, expected_report=self.loaded["report"]
                )
                self.status.setText("Exported " + p)
            except Exception as exc:
                self.error(exc)

    def vtu(self):
        if not self.loaded or isinstance(self.loaded["request"], (ForcedModeStudy, ForcedTimeStudy)):
            return
        p, _ = Q.QFileDialog.getSaveFileName(
            self,
            "New selected-time VTU outside archive",
            "forced-time.vtu",
            "VTU (*.vtu)",
        )
        if p:
            try:
                export_forced_vtu(
                    self.loaded["directory"],
                    p,
                    self.table.currentRow() + 1,
                    expected_report=self.loaded["report"],
                )
                self.status.setText("Exported " + p)
            except Exception as exc:
                self.error(exc)

    def load_plan(self):
        if self.busy():
            return
        p, _ = Q.QFileDialog.getOpenFileName(
            self, "Load prepared forced-response request", "", "JSON (*.json)"
        )
        if p:
            try:
                r = parse_request(_bytes(Path(p)).decode("utf-8"))
                self.clear_review()
                self.plan_text.setPlainText(r.model_dump_json(indent=2))
                self.tabs.setCurrentIndex(0)
            except Exception as exc:
                self.error(exc)

    def save_plan(self):
        if self.busy():
            return
        try:
            r = parse_request(self.plan_text.toPlainText())
            p, _ = Q.QFileDialog.getSaveFileName(
                self, "Save request", "forced-response.json", "JSON (*.json)"
            )
            if p:
                Path(p).write_text(r.model_dump_json(indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            self.error(exc)

    def open_archive(self):
        if self.busy():
            return
        p = Q.QFileDialog.getExistingDirectory(
            self, "Open checked forced response or sensitivity study"
        )
        if p:
            try:
                self.load_archive(p)
            except Exception as exc:
                self.error(exc)

    def reject(self):
        if self.busy():
            self.cancel.set()
            self.status.setText("Cancellation requested; waiting for native cleanup.")
            return
        self.timer.stop()
        if self.spatial:
            self.spatial.close()
        super().reject()

    def closeEvent(self, event):
        if self.busy():
            self.cancel.set()
            event.ignore()
            return
        self.reject()
        event.accept()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?")
    args = parser.parse_args(argv)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = ForcedDynamicsDialog(archive=args.archive)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
