"""Qt eigenmode controls; native jobs and archives remain desktop-independent."""

import math
import os
import numpy as np
from PySide6 import QtCore, QtWidgets as Q
from .solid_eigen import SolidEigenRequest
from .solid_workspace_ui import actions, button, label as ui_label, path_field, section


class EigenWorkbenchMixin:
    def init_eigen(self):
        self.eigen_loaded = None
        self._eigen_surface = None
        self.eigen_phase = 0.0
        self.eigen_timer = QtCore.QTimer(self)
        self.eigen_timer.setInterval(50)
        self.eigen_timer.timeout.connect(self.eigen_animation_tick)

    def build_eigen(self):
        panel = Q.QWidget()
        form = self.solve_form = Q.QFormLayout(panel)
        section(form, "Model and analysis")
        self.solve_summary = ui_label("", "readout")
        form.addRow(self.solve_summary)
        self._combo(
            form, "Analysis", "analysis", ["Static", "Modal", "Linear buckling", "Nonlinear static"]
        )
        self._entry(form, "Modes (1–20)", "eigenmodes", "6")
        self._entry(form, "Density [kg/m³]", "density", "2700")
        self._entry(form, "Stage timeout [s]", "eigentimeout", "300")
        self.modal_clear = self._button(form, "Clear loads (keep supports)", self.clear_loads)
        self.nonlinear_link = self._button(form, "Nonlinear settings…", lambda: self.show_setup_panel("Nonlinear"))
        section(form, "Solver")
        path_field(self, form, "CalculiX", "executable", self.choose_executable,
                   os.environ.get("ANVIL_CALCULIX_EXECUTABLE", ""))
        self.inputs["executable"].setPlaceholderText("CalculiX executable")
        self.solve_hint = ui_label("")
        form.addRow(self.solve_hint)
        self.solve_button = button(self, "Solve", self.solve, primary=True)
        form.addRow(self.solve_button)
        self._button(form, "Export CalculiX input…", self.export_input)
        self.toolbox.addItem(self.scroll_panel(panel), "4  Analysis and mode shapes")

        form = self.result_form
        self.mode_heading = section(form, "Mode shapes")
        self.modal_review = self._button(form, "Review modal participation and mass", self.open_modal_mass_ui)
        self._combo(form, "Review mode", "eigenmode", [])
        self._combo(
            form, "Normalized component", "eigencomponent", ["Magnitude", "X", "Y", "Z"]
        )
        self.eigen_amplitude = Q.QDoubleSpinBox()
        self.eigen_amplitude.setDecimals(6)
        self.eigen_amplitude.setRange(0, 100)
        self.eigen_amplitude.setValue(0.005)
        form.addRow("Display amplitude m", self.eigen_amplitude)
        self.eigen_animate = Q.QPushButton("Animate / pause shape")
        self.eigen_animate.clicked.connect(self.toggle_eigen_animation)
        form.addRow(self.eigen_animate)
        label = Q.QLabel(
            "Normalized vectors are dimensionless. Display amplitude and two-second animation cycle are visual choices. Buckling factors scale the reference dead loads; they are not safety factors."
        )
        label.setWordWrap(True)
        form.addRow(label)
        self.mode_note = label
        self.export_row = actions(self, form, ("Export CSV…", self.csv), ("Export VTU…", self.vtu))
        section(form, "Other reviews")
        self._button(form, "Review nonlinear run…", self.open_nonlinear_review)
        self._button(form, "Compare CFD pressure cases…", self.open_pressure_comparison)
        self.inputs["analysis"].currentTextChanged.connect(self.eigen_analysis_changed)
        for key in ["density", "eigenmodes", "eigentimeout"]:
            self.inputs[key].textEdited.connect(self.material_changed)
        for key in ["eigenmode", "eigencomponent"]:
            self.inputs[key].currentIndexChanged.connect(lambda *_: self.redraw())
        self.eigen_amplitude.valueChanged.connect(lambda *_: self.redraw())
        self.controls += [self.eigen_amplitude, self.eigen_animate]

    def invalidate_eigen(self):
        had_review = self.eigen_loaded is not None
        self.eigen_timer.stop()
        self.eigen_loaded = None
        self._eigen_surface = None
        if had_review:
            combo = self.inputs["eigenmode"]
            blocked = combo.blockSignals(True)
            try:
                combo.clear()
            finally:
                combo.blockSignals(blocked)
            self.inspector.clear()
        if hasattr(self, "field"):
            self.field.setEnabled(True)
            self.deformation.setEnabled(True)

    def eigen_analysis_changed(self, *_):
        self.invalidate_results()

    def active_eigen(self):
        if self.value("analysis") not in {"Modal", "Linear buckling"}:
            raise ValueError("Choose Modal or Linear buckling for an eigenanalysis request.")
        return SolidEigenRequest(
            case=self.active_case(),
            analysis="modal" if self.value("analysis") == "Modal" else "buckling",
            modes=int(self.value("eigenmodes")),
            density_kg_m3=(
                float(self.value("density"))
                if self.value("analysis") == "Modal"
                else None
            ),
            timeout_s=float(self.value("eigentimeout")),
        )

    def open_modal_mass_ui(self):
        try:
            from .modal_ui import ModalParticipationDialog
            from .eigen_archives import read_eigen_run

            if not self.eigen_loaded or self.eigen_loaded["request"].analysis != "modal":
                raise ValueError("Solve or open a checked modal run first.")
            loaded = read_eigen_run(self.eigen_loaded["directory"])
            if loaded["report"] != self.eigen_loaded["report"]:
                raise ValueError("Modal archive changed since review; reopen it.")
            ModalParticipationDialog(loaded, self).exec()
        except Exception as exc:
            self.error(exc)

    def run_modal_study_ui(self):
        if self.busy:
            return
        path, _ = Q.QFileDialog.getOpenFileName(self, "Run prepared modal study (independent of active model)", "", "ANVIL study (*.json)")
        if not path:
            return
        try:
            from .modal_studies import ModalStudyRequest
            from .io import read_utf8_text

            request = ModalStudyRequest.model_validate_json(read_utf8_text(path))
            self.start_job("modal-study", request, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def open_modal_study_ui(self):
        path = Q.QFileDialog.getExistingDirectory(self, "Open checked modal mesh study")
        if not path:
            return
        try:
            from .modal_ui import ModalStudyDialog
            from .modal_study_archives import read_modal_study

            ModalStudyDialog(read_modal_study(path), self).exec()
        except Exception as exc:
            self.error(exc)

    def clear_loads(self):
        try:
            c = self.active_case()
            c.forces = []
            c.surface_loads = []
            self.fixed(c)
        except Exception as exc:
            self.error(exc)

    def solve_eigen_ui(self):
        try:
            if self.geometry_dirty:
                raise ValueError("Generate the changed geometry before solving.")
            r = self.active_eigen()
            self.invalidate_eigen()
            self.loaded = None
            self.case = r.case
            self.redraw()
            self.start_job("eigen", r, executable=self.value("executable") or None)
        except Exception as exc:
            self.error(exc)

    def load_eigen_model(self, r):
        self.set_mesh(r.case.mesh)
        self.case = r.case
        self.inputs["analysis"].setCurrentText(
            "Modal" if r.analysis == "modal" else "Linear buckling"
        )
        for key, value in [
            ("E", r.case.material.young_modulus_pa),
            ("nu", r.case.material.poisson_ratio),
            ("density", r.density_kg_m3 or 2700),
            ("eigenmodes", r.modes),
            ("eigentimeout", r.timeout_s),
        ]:
            self.inputs[key].setText(str(value))
        self.refresh_tree()
        self.redraw()

    def load_eigen_review(self, loaded):
        self.load_eigen_model(loaded["request"])
        self.eigen_loaded = loaded
        combo = self.inputs["eigenmode"]
        combo.blockSignals(True)
        combo.clear()
        for m in loaded["result"]["modes"]:
            value = (
                f"{m['frequency_hz']:.7g} Hz"
                if m["frequency_hz"] is not None
                else f"factor {m['buckling_factor']:.7g}"
            )
            combo.addItem(f"{m['mode']}: {value}", m["mode"])
        combo.blockSignals(False)
        self.field.setEnabled(False)
        self.deformation.setEnabled(False)
        self.inspector.setPlainText(
            str(loaded["directory"]) + "\n" + "\n".join(loaded["result"]["warnings"])
        )
        self.statusBar().showMessage(
            "Native eigenpairs checked. Review normalized shapes and mesh sensitivity."
        )
        self.redraw()
        self.show_setup_panel("5  Results")

    def redraw_eigen(self, reset_camera=False):
        if not self.eigen_loaded:
            return False
        from .solid_scene import surface_grid
        from .eigen_archives import eigen_grid

        mnum = self.inputs["eigenmode"].currentData()
        if mnum is None:
            return True
        mode = self.mode.currentText()
        if mode != "Surface":
            self.eigen_timer.stop()
        m = self.eigen_loaded["result"]["modes"][mnum - 1]
        v = np.asarray(m["shape_unit_peak"])
        camera = self.plotter.camera_position
        self.plotter.clear_plane_widgets()
        self.plotter.clear()
        surface = surface_grid(self.mesh)
        self._eigen_surface = surface
        phase = math.sin(self.eigen_phase) if self.eigen_timer.isActive() else 1.0
        surface.points = (
            self.eigen_base_points() + self.eigen_amplitude.value() * phase * v
        )
        component = self.value("eigencomponent")
        field = "normalized_mode_" + (
            "magnitude" if component == "Magnitude" else component.lower()
        )
        surface[field] = (
            np.linalg.norm(v, axis=1)
            if component == "Magnitude"
            else v[:, "XYZ".index(component)]
        )
        if mode == "Surface":
            self.plotter.add_mesh(
                surface,
                scalars=field,
                cmap="turbo",
                show_edges=self.edges.isChecked(),
                name="body",
            )
        else:
            grid = eigen_grid(self.eigen_loaded, mnum)
            grid.points = surface.points.copy()
            if mode.startswith("Clip"):
                self.plotter.add_mesh_clip_plane(
                    grid,
                    normal=mode[-1].lower(),
                    scalars=field,
                    show_edges=self.edges.isChecked(),
                    cmap="turbo",
                )
            else:
                self.plotter.add_mesh_slice(
                    grid, normal=mode[-1].lower(), scalars=field, cmap="turbo"
                )
        if self.boundaries.isChecked():
            ids = sorted({s.node for s in self.case.supports})
            self.plotter.add_points(
                surface.points[ids], color="#7fe5ad", point_size=7, pickable=False
            )
        if reset_camera:
            self.camera("iso")
        else:
            self.plotter.camera_position = camera
            self.plotter.render()
        self.caption.setText(
            f"Mode {mnum}: normalized {component.lower()}, dimensionless. Display amplitude is visual only; animation speed is not physical frequency."
            + (" Base geometry includes the physical preload displacement." if "preload" in self.eigen_loaded else "")
        )
        return True

    def eigen_base_points(self):
        points = np.asarray(self.mesh.nodes)
        if self.eigen_loaded and "preload_displacement_m" in self.eigen_loaded["result"]:
            points = points + np.asarray(self.eigen_loaded["result"]["preload_displacement_m"])
        return points

    def toggle_eigen_animation(self):
        if not self.eigen_loaded:
            return
        if self.eigen_timer.isActive():
            self.eigen_timer.stop()
        else:
            self.mode.setCurrentText("Surface")
            self.eigen_phase = 0.0
            self.eigen_timer.start()
        self.redraw()

    def eigen_animation_tick(self):
        if (
            not self.eigen_loaded
            or self.busy
            or self.mode.currentText() != "Surface"
            or self._eigen_surface is None
        ):
            self.eigen_timer.stop()
            return
        self.eigen_phase += 2 * math.pi * 0.05 / 2
        m = self.eigen_loaded["result"]["modes"][
            self.inputs["eigenmode"].currentData() - 1
        ]
        self._eigen_surface.points = self.eigen_base_points() + self.eigen_amplitude.value() * math.sin(self.eigen_phase) * np.asarray(
            m["shape_unit_peak"]
        )
        self.plotter.render()

    def export_eigen_csv_ui(self, path):
        from .eigen_archives import export_eigen_csv

        self.checked_eigen_snapshot()
        return export_eigen_csv(self.eigen_loaded["directory"], path)

    def export_eigen_vtu_ui(self, path):
        from .eigen_archives import export_eigen_vtu

        self.checked_eigen_snapshot()
        return export_eigen_vtu(
            self.eigen_loaded["directory"],
            path,
            mode=self.inputs["eigenmode"].currentData(),
        )

    def checked_eigen_snapshot(self):
        from .eigen_archives import read_eigen_run

        if not self.eigen_loaded:
            raise ValueError("Open a checked eigenanalysis run first.")
        loaded = read_eigen_run(self.eigen_loaded["directory"])
        if loaded["report"] != self.eigen_loaded["report"]:
            raise ValueError("Eigenanalysis archive changed since review; reopen before export.")
        return loaded
