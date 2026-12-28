"""Display tessellation must never substitute for an FE model."""
import json
import os
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from anvil.cad_preview import MAX_TRIANGLES, display_geometry, read_preview


def test_face_edges_exclude_interior_diagonals():
    patch = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                      [[1, 0, 0], [0, 1, 0], [1, 1, 0]]], dtype=np.float32)
    points, faces, edges = display_geometry([patch])
    np.testing.assert_array_equal(points[faces], patch)
    assert len(points) == 4 and len(edges) == 4
    assert np.allclose(np.linalg.norm(np.diff(points[edges], axis=1), axis=2), 1)


def test_read_by_tag_not_file_order_and_reject_bad_geometry(tmp_path):
    (tmp_path / "preview.json").write_text(json.dumps({0: [7], 1: [2]}))
    path = tmp_path / "preview.stl"
    info = {"body_count": 2}

    def block(tag, x):
        return struct.pack("<80sI12fH", f"Gmsh Surface {tag}".encode(), 1,
                           1, 0, 0, x, 0, 0, x, 1, 0, x, 0, 1, 0)

    path.write_bytes(block(2, 4) + block(7, 1))
    groups = read_preview(tmp_path, info)
    assert groups[0][0][0, 0] == 1 and groups[1][0][0, 0] == 4
    for bad in (block(2, 0), block(7, np.nan) + block(2, 4), block(2, 1) * 2,
                struct.pack("<80sI", b"Gmsh Surface 7", MAX_TRIANGLES + 1)):
        path.write_bytes(bad)
        with pytest.raises(ValueError):
            read_preview(tmp_path, info)


@pytest.mark.skipif(os.environ.get("ANVIL_GMSH_TEST") != "1", reason="native CAD and Qt")
def test_hosted_aircraft_and_multi_body_preview(tmp_path, monkeypatch):
    pytest.importorskip("pyvistaqt")
    pytest.importorskip("skyfall")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.chdir(tmp_path)
    from PySide6 import QtCore, QtWidgets as Q
    from vtkmodules.vtkRenderingCore import vtkCellPicker
    from anvil.aircraft_presets import write_vulcan
    from anvil.solid_qt_ui import SolidWorkbench
    from skyfall.reactive_native import NativeDesignBridge
    from skyfall.suite_native import receive_geometry, capture_anvil, restore_anvil
    from test_interchange_native import cad_file
    from workbench_wait import wait_for_job

    qt = Q.QApplication.instance() or Q.QApplication([])
    w = SolidWorkbench(hosted=True)
    w.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
    w.show()
    errors = []
    w.error = lambda exc: errors.append(str(exc))
    view = w.cad_view

    def finish(action):
        qt.processEvents()
        assert w.busy and w.job_action == action
        assert not w.geometry_progress.isHidden()
        wait_for_job(qt, w, errors, action)
        assert w.geometry_progress.isHidden()

    try:
        qt.processEvents()
        # Offscreen Qt does not always deliver a native window resize.
        w.plotter.ren_win.SetSize(800, 600)
        aircraft = write_vulcan(tmp_path)
        assert receive_geometry(w, "ANVIL", aircraft, "a" * 64)
        finish("cad-inspect")
        assert w.mesh is None and w.case is None and w.surface_preview is None
        assert view.active and view.surfaces[0][0].n_cells > 100
        assert not list(tmp_path.rglob("mesh.json"))
        assert not receive_geometry(w, "ANVIL", aircraft, "a" * 64)
        w.open_next_step()
        assert "Volume mesh" in w.toolbox.itemText(w.toolbox.currentIndex())
        for style in ("Wireframe", "Shaded with edges", "Shaded"):
            view.style.setCurrentText(style)
            assert view.active and view.actors[0].visibility
        w.show_setup_panel("Geometry")
        assembly = cad_file(tmp_path, two=True)
        NativeDesignBridge.apply_anvil(SimpleNamespace(app=w),
            {"domains": {"geometry": "b" * 64}}, {"geometry": str(assembly)})
        finish("cad-inspect")
        assert sorted(view.actors) == [0, 1] and w.inputs["body"].currentIndex() == 0
        with pytest.raises(ValueError, match="Select one solid"):
            w.cad_options()
        item = view.bodies.item(0)
        item.setCheckState(QtCore.Qt.CheckState.Unchecked)
        assert not view.actors[0].visibility and view.actors[1].visibility
        renderer = w.plotter.renderer
        renderer.SetWorldPoint(.55, .025, .025, 1)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        picker = vtkCellPicker()
        assert picker.Pick(x, y, 0, renderer)
        w.picked(None, picker)
        assert w.cad_options()["body_index"] == 1
        w.open_next_step()
        assert "Volume mesh" in w.toolbox.itemText(w.toolbox.currentIndex())
        saved = capture_anvil(w)
        restore_anvil(w, saved, tmp_path)
        finish("cad-inspect")
        assert w.cad_options()["body_index"] == 1
        w.inputs["size"].setText("0.04")
        w.inputs["cad_mesh_profile"].setCurrentText("Curved CAD")
        w.generate()
        finish("mesh")
        assert not view.active and "body" in w.plotter.actors
        assert min(node[0] for node in w.mesh.nodes) == pytest.approx(.4)
        view.style.setCurrentText("Shaded")
        assert view.active and "cad-1" in w.plotter.actors
        view.style.setCurrentText("Structural mesh")
        assert "body" in w.plotter.actors
        w.inputs["units"].setCurrentText("cm")
        assert not view.surfaces
        with pytest.raises(ValueError, match="inspect"):
            w.cad_options()

        # Choosing CAD manually replaces the previous view, even with an active mesh.
        monkeypatch.setattr(Q.QFileDialog, "getOpenFileName", lambda *args: (str(aircraft), ""))
        w.choose_step()
        finish("cad-inspect")
        assert view.active and list(view.actors) == [0]
        assert w.geometry_dirty and not view.style.model().item(3).isEnabled()
        assert "body" not in w.plotter.actors
        # A live update that already owns a remesh must not race the preview.
        w._skyfall_design_bridge = SimpleNamespace(pipeline={"phase": "start"})
        NativeDesignBridge.apply_anvil(SimpleNamespace(app=w),
            {"domains": {"geometry": "c" * 64}}, {"geometry": str(assembly)})
        qt.processEvents()
        assert not w.busy and not view.timer.isActive() and not view.surfaces
        assert w.inputs["body"].count() == 1
        stages = w.geometry_progress
        report = tmp_path / "mesh-progress.json"
        stages.begin("mesh", True)(report)
        for index, stage in enumerate(stages.stages, 1):
            report.write_text(json.dumps({"stage": stage}))
            stages.refresh()
            assert stages.value() == index
            assert stages.text() == stages.LABELS[stage]
    finally:
        w.close()
        qt.processEvents()
