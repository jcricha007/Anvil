"""Planar contact recipe editor and read-only, replayed result review."""

import argparse
import os
from pathlib import Path
from queue import Queue, Empty
from threading import Event, Thread
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from .contact import ContactRecipe, prepare_contact
from .contact_runs import solve_contact, ContactReview
from .io import case_digest


def contact_worker(queue, recipe, root, executable, cancel):
    try:
        r = prepare_contact(recipe, root / "meshes", cancel_event=cancel)
        path = solve_contact(
            r, root / "solves", executable=executable, cancel_event=cancel
        )
        review = ContactReview(path)
        if case_digest(review.loaded["request"].recipe) != case_digest(recipe):
            raise ValueError(
                "Completed contact recipe differs from the submitted request."
            )
        queue.put((review, None))
    except Exception as exc:
        queue.put((None, str(exc)))


class ContactDialog(Q.QDialog):
    def __init__(self, parent=None, *, archive=None):
        super().__init__(parent)
        self.setWindowTitle("ANVIL | Planar frictionless contact")
        self.resize(1200, 850)
        self.review = None
        self.thread = None
        self.messages = Queue()
        self.cancel_event = Event()
        layout = Q.QVBoxLayout(self)
        self.tabs = Q.QTabWidget()
        layout.addWidget(self.tabs)
        setup = Q.QWidget()
        form = Q.QFormLayout(setup)
        self.inputs = {}
        recipe = ContactRecipe()
        for key, label in [
            ("left_length_m", "Left length [m]"),
            ("right_length_m", "Right length [m]"),
            ("width_m", "Width [m]"),
            ("height_m", "Height [m]"),
            ("left_mesh_size_m", "Left bulk mesh size [m]"),
            ("right_mesh_size_m", "Right bulk mesh size [m]"),
            ("interface_size_m", "Interface refinement size [m] (blank = uniform)"),
            ("left_young_pa", "Left Young modulus [Pa]"),
            ("right_young_pa", "Right Young modulus [Pa]"),
            ("poisson_ratio", "Poisson ratio [0–0.35; nonzero requires equal moduli]"),
            ("initial_gap_m", "Initial gap [m]"),
            ("penalty_pa_per_m", "Normal penalty stiffness [Pa/m]"),
            ("approach_targets_m", "Approach targets [m], comma separated"),
            ("timeout_s", "Timeout for complete native cycle [s]"),
        ]:
            value = getattr(recipe, key)
            text = (
                ", ".join(map(str, value))
                if isinstance(value, list)
                else ("" if value is None else str(value))
            )
            widget = Q.QLineEdit(text)
            self.inputs[key] = widget
            form.addRow(label, widget)
        self.executable = Q.QLineEdit(os.environ.get("ANVIL_CALCULIX_EXECUTABLE", ""))
        form.addRow("CalculiX 2.23 executable", self.executable)
        browse = Q.QPushButton("Choose CalculiX…")
        browse.clicked.connect(self.choose_solver)
        form.addRow(browse)
        self.output = Q.QLineEdit(str(Path("runs").resolve()))
        form.addRow("Output directory", self.output)
        self.solve_button = Q.QPushButton("Mesh and solve contact cycle")
        self.solve_button.clicked.connect(self.solve)
        form.addRow(self.solve_button)
        self.cancel_button = Q.QPushButton("Cancel active job")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_event.set)
        form.addRow(self.cancel_button)
        scope = Q.QLabel(
            "Two axial blocks with separate meshes. Left xmin is fixed in X; right xmax follows the approach. Both ymin and zmin planes have normal rollers. Nonzero Poisson ratio requires equal Young moduli. Positive approach closes the gap. Finite penalty compliance allows small penetration. No friction, CAD contact, rotation, plasticity or thermal contact."
        )
        scope.setWordWrap(True)
        form.addRow(scope)
        self.tabs.addTab(setup, "Contact setup")
        page = Q.QWidget()
        v = Q.QVBoxLayout(page)
        self.table = Q.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            [
                "Target / stage / increment",
                "Approach [m]",
                "State",
                "Force on right +X [N]",
                "Signed gap [m]",
                "Max pressure [Pa]",
                "Worst check / limit",
            ]
        )
        self.table.setEditTriggers(Q.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            Q.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.currentCellChanged.connect(self.selected)
        v.addWidget(self.table, 2)
        self.detail = Q.QPlainTextEdit()
        self.detail.setReadOnly(True)
        v.addWidget(self.detail, 2)
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

        self.figure = Figure(figsize=(8, 3))
        self.canvas = FigureCanvasQTAgg(self.figure)
        v.addWidget(self.canvas, 2)
        buttons = Q.QHBoxLayout()
        v.addLayout(buttons)
        self.review_buttons = []
        for title, slot in [
            ("Review spatial result", self.spatial),
            ("Export checked history CSV", self.csv),
            ("Export selected VTU", self.vtu),
        ]:
            b = Q.QPushButton(title)
            b.clicked.connect(slot)
            b.setEnabled(False)
            buttons.addWidget(b)
            self.review_buttons.append(b)
        self.tabs.addTab(page, "Checked results")
        self.status = Q.QLabel("Load a checked archive or solve a new recipe.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bottom = Q.QHBoxLayout()
        layout.addLayout(bottom)
        for title, slot in [
            ("Open checked contact archive", self.open_archive),
            ("Save recipe JSON", self.save_recipe),
            ("Load recipe JSON", self.load_recipe),
            ("Close", self.reject),
        ]:
            button = Q.QPushButton(title)
            button.clicked.connect(slot)
            bottom.addWidget(button)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.poll)
        if archive:
            self.load_review(ContactReview(archive))

    def error(self, exc):
        self.status.setText(str(exc))
        Q.QMessageBox.warning(self, "ANVIL contact", str(exc))

    def recipe(self):
        data = {}
        for key, w in self.inputs.items():
            text = w.text().strip()
            data[key] = (
                [float(v) for v in text.split(",")]
                if key == "approach_targets_m"
                else (None if key == "interface_size_m" and not text else float(text))
            )
        return ContactRecipe(**data)

    def choose_solver(self):
        path, _ = Q.QFileDialog.getOpenFileName(self, "CalculiX 2.23 executable")
        if path:
            self.executable.setText(path)

    def solve(self):
        if self.thread and self.thread.is_alive():
            return
        try:
            r = self.recipe()
        except Exception as exc:
            self.error(exc)
            return
        self.cancel_event.clear()
        self.solve_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText(
            "Meshing both bodies, solving and replaying every accepted increment…"
        )
        self.thread = Thread(
            target=contact_worker,
            args=(
                self.messages,
                r,
                Path(self.output.text()),
                self.executable.text() or None,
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
        frames = review.loaded["result"]["frames"]
        self.table.setRowCount(len(frames))
        for i, f in enumerate(frames):
            values = [
                f"{f['step']} / {f['stage']} / {f['increment']}",
                f["approach_m"],
                f["state"],
                f["contact_force_on_right_n"][0],
                f["signed_gap_m"],
                f["pressure_range_pa"][1],
                max(v["utilization"] for v in f["checks"].values()),
            ]
            for j, value in enumerate(values):
                self.table.setItem(
                    i,
                    j,
                    Q.QTableWidgetItem(
                        f"{value:.8g}" if isinstance(value, float) else str(value)
                    ),
                )
        self.table.resizeColumnsToContents()
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        for step in sorted({f["step"] for f in frames}):
            fs = [f for f in frames if f["step"] == step]
            ax.plot(
                [f["approach_m"] for f in fs],
                [f["contact_force_on_right_n"][0] for f in fs],
                ".-",
                label=f"Step {step}",
            )
        ax.set_xlabel("Prescribed approach [m]")
        ax.set_ylabel("Compression force on right body [N]")
        ax.grid()
        ax.legend()
        self.figure.tight_layout()
        self.canvas.draw()
        index = max(range(len(frames)), key=lambda i: frames[i]["pressure_range_pa"][1])
        self.table.setCurrentCell(index, 0)
        self.selected()
        for b in self.review_buttons:
            b.setEnabled(True)
        self.tabs.setCurrentIndex(1)
        self.status.setText(
            f"Every accepted increment replayed from native output. {review.loaded['directory']}\nPseudo-time is load progression. Signed gap > 0 is opening; < 0 is finite-penalty penetration."
        )

    def selected(self, *_):
        if not self.review or self.table.currentRow() < 0:
            return
        f = self.review.loaded["result"]["frames"][self.table.currentRow()]
        text = [
            f"Target {f['step']}, stage {f['stage']}, increment {f['increment']} | {f['state']} | native contact points: {f['contact_points']}",
            f"Strain energy [J]: {f['strain_energy_j']:.9g} | Penalty energy [J]: {f['penalty_energy_j']:.9g}",
            f"Contact force on right XYZ [N]: {f['contact_force_on_right_n']}",
            f"Actuator force on model XYZ [N]: {f['actuator_force_on_model_n']}",
            "Check utilization = error / limit; each must be <= 1.",
        ]
        text += [
            f"{k}: {v['utilization']:.7g} (error {v['error']:.7g}; limit {v['limit']:.7g})"
            for k, v in f["checks"].items()
        ]
        self.detail.setPlainText("\n".join(text))

    def open_archive(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Checked contact archive")
        if path:
            try:
                self.load_review(ContactReview(path))
            except Exception as exc:
                self.error(exc)

    def save_recipe(self):
        try:
            r = self.recipe()
            path, _ = Q.QFileDialog.getSaveFileName(
                self, "Save contact recipe", "", "JSON (*.json)"
            )
            if path:
                with Path(path).open("x", encoding="utf-8") as f:
                    f.write(r.model_dump_json(indent=2) + "\n")
        except Exception as exc:
            self.error(exc)

    def load_recipe(self):
        path, _ = Q.QFileDialog.getOpenFileName(
            self, "Contact recipe", "", "JSON (*.json)"
        )
        if path:
            try:
                from .beam_archives import _bytes

                r = ContactRecipe.model_validate_json(_bytes(Path(path)))
                for key, w in self.inputs.items():
                    value = getattr(r, key)
                    w.setText(
                        ", ".join(map(str, value))
                        if isinstance(value, list)
                        else ("" if value is None else str(value))
                    )
            except Exception as exc:
                self.error(exc)

    def csv(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "New contact history CSV", "", "CSV (*.csv)"
        )
        if path:
            try:
                self.review.export_csv(path)
            except Exception as exc:
                self.error(exc)

    def vtu(self):
        path, _ = Q.QFileDialog.getSaveFileName(
            self, "New contact VTU", "", "VTU (*.vtu)"
        )
        if path:
            try:
                self.review.export_vtu(path, self.table.currentRow())
            except Exception as exc:
                self.error(exc)

    def spatial(self):
        try:
            loaded = self.review.fresh()
            ContactSpatialDialog(loaded, self.table.currentRow(), self).exec()
        except Exception as exc:
            self.error(exc)

    def reject(self):
        if self.thread and self.thread.is_alive():
            self.cancel_event.set()
            self.status.setText(
                "Cancelling native work; wait for the retained evidence path before closing."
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


class ContactSpatialDialog(Q.QDialog):
    def __init__(self, loaded, index, parent=None):
        super().__init__(parent)
        from pyvistaqt import QtInteractor

        self.loaded = loaded
        self.index = index
        self.setWindowTitle("ANVIL | Checked contact spatial result")
        self.resize(1150, 800)
        layout = Q.QVBoxLayout(self)
        bar = Q.QHBoxLayout()
        layout.addLayout(bar)
        self.frame = Q.QComboBox()
        for f in loaded["result"]["frames"]:
            self.frame.addItem(
                f"Step {f['step']} / increment {f['increment']} | {f['state']}"
            )
        self.frame.setCurrentIndex(index)
        bar.addWidget(self.frame)
        self.field = Q.QComboBox()
        self.field.addItems(
            [
                "Physical displacement magnitude [m]",
                "Maximum unaveraged IP von Mises [Pa]",
                "Maximum contact-point pressure per slave face [Pa]",
                "Physical transverse displacement Y [m]",
                "Physical transverse displacement Z [m]",
            ]
        )
        bar.addWidget(self.field)
        self.scale = Q.QDoubleSpinBox()
        self.scale.setRange(0, 1000)
        self.scale.setValue(1)
        bar.addWidget(Q.QLabel("Display deformation scale"))
        bar.addWidget(self.scale)
        self.plotter = QtInteractor(self, auto_update=False, multi_samples=0)
        layout.addWidget(self.plotter.interactor, 1)
        self.plotter.set_background("#10212b")
        self.plotter.add_axes()
        self.caption = Q.QLabel()
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        close = Q.QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.frame.currentIndexChanged.connect(self.draw)
        self.field.currentIndexChanged.connect(self.draw)
        self.scale.valueChanged.connect(self.draw)
        self.draw()
        self.plotter.view_isometric()
        self.plotter.reset_camera()

    def draw(self, *_):
        import pyvista as pv
        from .solids import FACES

        r = self.loaded["request"]
        f = self.loaded["result"]["frames"][self.frame.currentIndex()]
        x, t = r.arrays()
        u = np.asarray(f["displacement_m"])
        grid = pv.UnstructuredGrid(
            np.c_[np.full(len(t), 10), t].ravel(),
            np.full(len(t), 24, np.uint8),
            x + self.scale.value() * u,
        )
        self.plotter.remove_actor("body", render=False)
        self.plotter.remove_actor("pressure", render=False)
        self.grid = grid
        field = self.field.currentIndex()
        title = self.field.currentText()
        if field != 2:
            values = (
                np.linalg.norm(u, axis=1)
                if field == 0
                else (u[:, field - 2] if field >= 3 else np.max(f["ip_von_mises_pa"], axis=1))
            )
            if field != 1:
                grid.point_data["value"] = values
            else:
                grid.cell_data["value"] = values
            self.plotter.add_mesh(
                grid,
                scalars="value",
                show_edges=True,
                name="body",
                reset_camera=False,
                scalar_bar_args=dict(title=title, color="white"),
                clim=(0, max(float(np.max(values)), 1e-30)),
            )
        else:
            self.plotter.add_mesh(
                grid,
                color="#a9bdc8",
                opacity=0.2,
                show_edges=True,
                name="body",
                reset_camera=False,
            )
            faces = []
            values = []
            eo = len(r.left.tetrahedra)
            maxima = {}
            for q in f["contact_face_point_values"]:
                key = (q["element"], q["face"])
                maxima[key] = max(maxima.get(key, 0), q["pressure_pa"])
            for e, face in r.right.face_regions["xmin"]:
                nodes = t[e + eo, list(FACES[face - 1])]
                # Four linear display triangles preserve each six-node face's topology.
                for a, b, c in [(0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5)]:
                    faces.extend([3, int(nodes[a]), int(nodes[b]), int(nodes[c])])
                    values.append(maxima.get((e + eo, face), 0.0))
            surface = pv.PolyData(grid.points, np.asarray(faces))
            surface.cell_data["pressure_pa"] = values
            self.surface = surface
            self.plotter.add_mesh(
                surface,
                scalars="pressure_pa",
                show_edges=True,
                name="pressure",
                reset_camera=False,
                clim=(0, max(max(values), 1.0)),
                scalar_bar_args=dict(title=title, color="white"),
            )
        self.caption.setText(
            f"{f['state']} | Physical signed gap {f['signed_gap_m']:.9g} m | Pressure {f['pressure_range_pa']} Pa. Scale changes display only. Contact pressure uses the maximum native point value on each slave face; inactive faces display zero. The reported gap uses physical coordinates."
        )

    def done(self, result):
        self.plotter.close()
        super().done(result)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?")
    args = parser.parse_args(argv)
    app = Q.QApplication.instance() or Q.QApplication([])
    dialog = ContactDialog(archive=args.archive)
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
