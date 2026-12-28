"""Isolated real Qt/VTK workflow; never mix Qt and Tk event loops in pytest."""

import sys, time, os, json
from pathlib import Path
import numpy as np
from PySide6 import QtWidgets
from vtkmodules.vtkRenderingCore import vtkCellPicker
from anvil.solid_qt_ui import SolidWorkbench
from anvil.solids import SolidCase
from anvil.solid_archives import read_solid_run

sys.path.insert(0, str(Path(__file__).parent))
from test_solids import archive
from workbench_wait import wait_for_job


def run(output):
    app = QtWidgets.QApplication([])
    w = SolidWorkbench()
    w.resize(1480, 940)
    w.show()
    errors = []
    w.error = lambda exc: errors.append(str(exc))
    try:
        for _ in range(12):
            app.processEvents()
        assert w.plotter.ren_win.GetClassName() == "vtkGenericOpenGLRenderWindow"
        c = SolidCase.model_validate_json(
            (Path(__file__).parent / "fixtures/solid_native/request.json").read_text(
                encoding="utf-8"
            )
        )
        loaded = read_solid_run(archive(output, c))
        w.load_review(loaded)
        body = None
        for field in [
            "Displacement X m",
            "Nodal stress YZ Pa",
            "Unaveraged Gauss peak VM Pa",
            "Nodal principal min Pa",
        ]:
            w.field.setCurrentText(field)
            app.processEvents()
            actor = w.plotter.actors["body"]
            if body is not None:
                assert actor is body
            body = actor
            from anvil.solid_qt_ui import FIELDS
            key = FIELDS[field]
            assert actor.mapper.array_name == key and key in w.plotter.scalar_bars
            association = "cell" if field.startswith("Unaveraged") else "point"
            assert actor.mapper.scalar_map_mode == association
        w.deformation.setValue(20.0)
        for mode in ["Clip X", "Section Y", "Clip Z", "Surface"]:
            w.mode.setCurrentText(mode)
            app.processEvents()
        w.deformation.setValue(0.0)
        w.camera("iso")
        w.plotter.render()
        # Use a real VTK cell picker on the actual exterior surface dataset.
        renderer = w.plotter.renderer
        renderer.SetWorldPoint(1 / 3, 1 / 3, 1 / 3, 1.0)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        picker = vtkCellPicker()
        picker.SetTolerance(0.01)
        assert picker.Pick(x, y, 0, renderer)
        w.picked(picker.GetPickPosition(), picker)
        assert w.selected_region in c.mesh.face_regions
        assert "Nearest input node" in w.inspector.toPlainText()
        w.inputs["region"].setCurrentText("face_1")
        w.fix_face()
        assert w.loaded is None
        assert len(w.case.supports) == 6
        w.inputs["region"].setCurrentText("face_3")
        w.inputs["fz"].setText("-250")
        w.add_load()
        assert w.case.surface_loads[-1].total_force_n[2] == -250
        w.geometry_changed()
        w.solve()
        assert "Generate a new volume mesh" in errors.pop()
        # A slow import must keep processing UI events, expose cancellation,
        # and retain the existing mesh when the job is cancelled.
        import anvil.solid_qt_ui as ui

        original_worker = ui.solid_worker
        previous_mesh = w.mesh

        def waiting_worker(messages, action, request, root, options):
            assert options["cancel_event"].wait(5), "UI did not cancel the import"
            messages.put((action, None, None, RuntimeError("Mesh cancelled")))

        ui.solid_worker = waiting_worker
        try:
            w.generate()
            assert w.busy and w.cancel_mesh_button.isEnabled()
            until = time.monotonic() + 0.3
            while time.monotonic() < until:
                app.processEvents()
                time.sleep(0.01)
            assert "elapsed" in w.statusBar().currentMessage()
            w.cancel_mesh_button.click()
            until = time.monotonic() + 5
            while w.busy and time.monotonic() < until:
                app.processEvents()
                time.sleep(0.01)
            assert not w.busy
            assert not w.cancel_mesh_button.isEnabled()
            assert w.mesh is previous_mesh
            assert "cancelled" in errors.pop().lower()
            closing = SolidWorkbench()
            try:
                closing.show()
                closing.generate()
                closing.close()
                until = time.monotonic() + 5
                while closing.busy and time.monotonic() < until:
                    app.processEvents()
                    time.sleep(0.01)
                assert not closing.busy
                assert not closing.isVisible()
            finally:
                closing.close()
        finally:
            ui.solid_worker = original_worker
        if os.environ.get("ANVIL_CALCULIX_EXECUTABLE"):
            w.inputs["shape"].setCurrentText("box")
            w.inputs["size"].setText(".04")
            w.generate()
            wait_for_job(app, w, errors, "native volume mesh")
            assert not w.busy
            assert w.mesh is not None
            assert "xmin" in w.mesh.face_regions
            w.inputs["region"].setCurrentText("xmin")
            w.fix_face()
            w.inputs["region"].setCurrentText("xmax")
            w.inputs["fz"].setText("-100")
            w.add_load()
            w.solve()
            wait_for_job(app, w, errors, "native static solve")
            assert not w.busy
            assert w.loaded and w.loaded["result"]["passed"], errors
            w.deformation.setValue(100.0)
            w.mode.setCurrentText("Section X")
            app.processEvents()
            w.mode.setCurrentText("Surface")
            w.camera("iso")
        # New import UI uses actual file parsers and background services.
        from test_interchange import inp_file
        from test_interchange_native import cad_file

        source = inp_file(output / "ui-ntop.inp")
        w.inputs["importfile"].setText(str(source))
        w.inputs["importunits"].setCurrentText("mm")
        w.import_file()
        wait_for_job(app, w, errors, "FE mesh import")
        assert not w.busy and "BASE_FACE" in w.mesh.face_regions, errors
        assert w.inputs["nodeset"].count() == 2
        w.inputs["nodeset"].setCurrentText("BASE")
        w.fix_node_set()
        assert len(w.case.supports) == 6, errors
        retained = w.mesh
        surface = output / "ui-open.obj"
        surface.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        w.inputs["importfile"].setText(str(surface))
        w.import_file()
        detail = wait_for_job(app, w, errors, "surface preview import")
        assert w.surface_preview is not None, detail
        assert w.mesh is retained
        w.solve()
        assert "Surface preview" in errors.pop()
        # Converting a surface to a volume is an explicit background action.
        import trimesh

        closed = output / "ui-closed.obj"
        box = trimesh.creation.box(extents=[300, 50, 50])
        box.apply_translation([150, 25, 25])
        box.export(closed)
        w.inputs["importfile"].setText(str(closed))
        w.inputs["importunits"].setCurrentText("mm")
        w.inputs["size"].setText(".04")
        w.mesh_imported_surface()
        wait_for_job(app, w, errors, "surface volume mesh")
        assert not w.busy and w.surface_preview is None, errors
        assert w.mesh.provenance["surface_volume_meshed"]
        assert not w.geometry_dirty
        w.study()
        assert "imported mesh" in errors.pop().lower()
        assert w.inputs["ntopinput"].text() == "ANVIL export path"
        # Inspection selects one body without treating an assembly as one solid.
        source = cad_file(output, two=True)
        w.inputs["shape"].setCurrentText("step")
        w.inputs["step"].setText(str(source))
        w.inputs["units"].setCurrentText("mm")
        w.inspect_cad()
        wait_for_job(app, w, errors, "CAD body inspection")
        assert not w.busy and w.inputs["body"].count() == 3, errors
        w.inputs["body"].setCurrentIndex(2)
        assert w.cad_options()["body_index"] == 1
        w.inputs["size"].setText(".04")
        w.generate()
        wait_for_job(app, w, errors, "selected CAD body mesh")
        assert not w.busy and w.surface_preview is None, errors
        np.testing.assert_allclose(np.min(w.mesh.nodes, axis=0), [0.4, 0, 0], atol=1e-9)
        # Real native eigenanalysis workflow runs on the user's desktop display.
        if os.environ.get("ANVIL_CALCULIX_EXECUTABLE"):
            from anvil.solid_eigen import SolidEigenRequest

            fixtures = Path(__file__).parent / "fixtures/eigen_native"
            for kind in ["modal", "buckling"]:
                req = SolidEigenRequest.model_validate_json(
                    (fixtures / kind / "request.json").read_text()
                )
                w.load_eigen_model(req)
                w.solve()
                wait_for_job(app, w, errors, "native eigenanalysis")
                assert not w.busy and w.eigen_loaded is not None, errors
                assert w.eigen_loaded["request"].analysis == kind and w.loaded is None
                assert not w.field.isEnabled() and w.inputs["eigenmode"].count() == 3
                w.inputs["eigenmode"].setCurrentIndex(1)
                w.eigen_amplitude.setValue(0.007)
                before = w._eigen_surface.points.copy()
                w.toggle_eigen_animation()
                for _ in range(3):
                    w.eigen_animation_tick()
                assert not np.allclose(w._eigen_surface.points, before)
                w.toggle_eigen_animation()
                assert not w.eigen_timer.isActive()

                class EigenPicker:
                    def GetDataSet(self):
                        return w._eigen_surface

                    def GetCellId(self):
                        return 0

                i = w._eigen_surface.get_cell(0).point_ids[-1]
                w.picked(w._eigen_surface.points[i], EigenPicker())
                assert f"Nearest input node {i}" in w.inspector.toPlainText()
                assert "dimensionless" in w.inspector.toPlainText()
                w.mode.setCurrentText("Section X")
                app.processEvents()
                w.mode.setCurrentText("Surface")
                loaded_eigen = w.eigen_loaded
                # Exercise the actual file-dialog routes, including selected
                # mode metadata and reopening a checked native archive.
                old_directory = QtWidgets.QFileDialog.getExistingDirectory
                old_export_save = QtWidgets.QFileDialog.getSaveFileName
                try:
                    csv_root = output / (kind + "-csv")
                    QtWidgets.QFileDialog.getExistingDirectory = lambda *a, **k: str(
                        csv_root
                    )
                    w.csv()
                    assert (
                        len(list(csv_root.glob("eigen-csv-*/modes.csv"))) == 1
                    ), errors
                    vtu_path = output / (kind + "-mode-02.vtu")
                    QtWidgets.QFileDialog.getSaveFileName = lambda *a, **k: (
                        str(vtu_path),
                        "",
                    )
                    w.vtu()
                    import pyvista as pv

                    exported = pv.read(vtu_path)
                    assert exported.field_data["mode"][0] == 2
                    assert "displacement_m" not in exported.point_data
                    np.testing.assert_allclose(
                        exported["normalized_mode_vector"],
                        loaded_eigen["result"]["modes"][1]["shape_unit_peak"],
                    )
                    QtWidgets.QFileDialog.getExistingDirectory = lambda *a, **k: str(
                        loaded_eigen["directory"]
                    )
                    w.open_run()
                    assert w.eigen_loaded["request"] == req, errors
                finally:
                    QtWidgets.QFileDialog.getExistingDirectory = old_directory
                    QtWidgets.QFileDialog.getSaveFileName = old_export_save
                saved = output / (kind + "-model.json")
                old_save = QtWidgets.QFileDialog.getSaveFileName
                old_open = QtWidgets.QFileDialog.getOpenFileName
                try:
                    QtWidgets.QFileDialog.getSaveFileName = lambda *a, **k: (
                        str(saved),
                        "",
                    )
                    w.save_model()
                    assert (
                        SolidEigenRequest.model_validate_json(saved.read_text()) == req
                    )
                    QtWidgets.QFileDialog.getOpenFileName = lambda *a, **k: (
                        str(saved),
                        "",
                    )
                    w.open_model()
                    assert w.eigen_loaded is None and w.active_eigen() == req
                finally:
                    QtWidgets.QFileDialog.getSaveFileName = old_save
                    QtWidgets.QFileDialog.getOpenFileName = old_open
                w.load_eigen_review(loaded_eigen)
                w.inputs["density"].textEdited.emit("3000")
                assert w.eigen_loaded is None and not w.eigen_timer.isActive()
                assert w.inputs["eigenmode"].count() == 0
                assert str(loaded_eigen["directory"]) not in w.inspector.toPlainText()
        w.toolbox.setCurrentIndex(1)
        assert not errors, errors
        w.plotter.screenshot(str(output / "embedded-3d.png"))
        w.grab().save(str(output / "workbench.png"))
        assert (output / "embedded-3d.png").stat().st_size > 5000
    finally:
        w.close()
        app.processEvents()


if __name__ == "__main__":
    output = Path(sys.argv[1])
    run(output)
    (output / "desktop-acceptance-complete.json").write_text(
        json.dumps({"status": "complete"}), encoding="utf-8"
    )
