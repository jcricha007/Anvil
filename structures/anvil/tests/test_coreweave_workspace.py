import os
import numpy as np
import pytest

from anvil.coreweave_analysis import save
from oxcart_coreweave.geometry_project import decode_project
from oxcart_coreweave.workspace_mesh import Panel
from test_coreweave_field import two_zone
from test_coreweave_panel import P
from test_coreweave_surface import curved, SET, skin
from test_coreweave_sandwich_zone import sandwich, SETUP


def test_replay_shapes(two_zone, curved, sandwich, tmp_path):
    for raw, setup, count in [(two_zone(), P, 16), (curved(SET), SET, 2), (sandwich(), SETUP, 4)]:
        path = tmp_path/setup["version"]
        request = dict(case="demo", setup=setup, policy={})
        result = save(raw, request, path)
        project = decode_project(raw)
        panel = Panel.load(project, path)
        assert len(panel.stations[1]) == count
        assert len(panel.quads) == setup["nx"]*setup["ny"]
        assert panel.boundaries()[0].shape[1] == 3
        np.testing.assert_allclose(panel.quads[0, 0], project.preview.faces[0].points_mm[0])
        from copy import deepcopy
        bad = deepcopy(result)
        bad["map"]["corners_m"][0][1] = [x*1000 for x in bad["map"]["corners_m"][0][1]]
        with pytest.raises(ValueError, match="units"):
            Panel.from_result(project, request, bad)
        next(iter(project.layups.values()))["plies"][0]["angle_deg"] += 1
        with pytest.raises(ValueError, match="changed"):
            Panel.from_result(project, request, result)


@pytest.mark.skipif(not os.getenv("COREWEAVE_3D_TEST"), reason="requires native display")
def test_pick_element(two_zone, tmp_path):
    from PySide6.QtWidgets import QApplication
    from oxcart_coreweave.viewport import Workspace
    app = QApplication.instance() or QApplication([])
    raw = two_zone()
    save(raw, dict(case="test", setup=P, policy={}), tmp_path/"panel")
    events = []
    view = Workspace(raw, events.append)
    view.show()
    try:
        app.processEvents()
        overlay = view.overlay
        overlay.load(str(tmp_path/"panel"))
        view.plot.view_xy()
        view.plot.reset_camera()
        view.plot.render()
        renderer = view.plot.renderer
        # Offscreen Qt can lay out the widget without resizing its VTK window.
        # A zero-sized window projects every world coordinate onto (0, 0).
        if app.platformName() == "offscreen" and not all(renderer.GetSize()):
            renderer.GetRenderWindow().SetSize(view.plot.width(), view.plot.height())
        assert min(renderer.GetSize()) > 0
        renderer.SetWorldPoint(150, 75, 0, 1)
        renderer.WorldToDisplay()
        view.pick(*renderer.GetDisplayPoint()[:2])
        assert "Element 4 · B" in overlay.detail.text()
        renderer.SetWorldPoint(50, 25, 0, 1)
        renderer.WorldToDisplay()
        view.pick(*renderer.GetDisplayPoint()[:2])
        assert "Element 1 · A" in overlay.detail.text()
        assert "stations" in renderer.actors
        overlay.mode.setCurrentIndex(1)
        assert not view.actor.GetVisibility() and view.reference.isHidden()
        overlay.pick(0)
        assert "Ply ID" in overlay.detail.text()
        assert "600" in overlay.legend.text()
        assert not events
        view.edit.click()
        assert events[-1]["action"] == "edit" and events[-1]["face"] == 1
        overlay.set_baseline(overlay.panel)
        assert overlay.mode.currentIndex() == 2
        assert "Baseline" in overlay.legend.text()
        overlay.pick(0)
        view.edit.click()
        assert len(events) == 1
        overlay.visible.setChecked(False)
        assert view.actor.GetVisibility() and not view.reference.isHidden()
        assert overlay.actor is None and "stations" not in renderer.actors
    finally:
        view.close()
        app.processEvents()


def test_trace_local_peak(two_zone):
    from anvil.coreweave_screen import screen
    from test_coreweave_field import sample
    from oxcart_coreweave.workspace_evidence import values, source
    raw = two_zone()
    project = decode_project(raw)
    field = sample(raw)
    field["rows"][1]["loads"][0] = 10000.
    report = screen(field)
    stations = {eid: [(r, np.array(r["position_m"])*1000) for r in field["rows"]
                      if r["element"] == eid] for eid in field["elements"]}
    panel = Panel(project, {}, report, np.array(report["corners_m"])*1000, stations,
                  {v["zone"]: k for k, v in project.identities.items()})
    assert values(panel)[1].max() == pytest.approx(10)
    detail = source(panel, 1)
    assert "station 2" in detail and report["rows"]["1"]["ply_id"] in detail
    assert "Strength unassessed" in detail


def test_revisions_and_unassessed(two_zone, sandwich, tmp_path):
    from oxcart_coreweave.workspace_evidence import load_baseline, shared_scale, summary, source
    for name, angles in [("base", (0, 90)), ("new", (90, 0))]:
        raw = two_zone(angles=angles)
        save(raw, dict(case="pull", setup=P, policy={}), tmp_path/name)
    current = Panel.load(decode_project(raw), tmp_path/"new")
    old = load_baseline(current, tmp_path/"base")
    assert shared_scale(current, old)[2] == shared_scale(old, current)[2]
    assert "A 600 N" in summary(old) and "A 50 N" in summary(current)
    assert "32 g" in summary(current)
    old.request["case"] = "other"
    with pytest.raises(ValueError, match="matching"):
        shared_scale(current, old)
    raw = sandwich()
    save(raw, dict(case="bend", setup=SETUP, policy={}), tmp_path/"sandwich")
    detail = source(Panel.load(decode_project(raw), tmp_path/"sandwich"), 1)
    assert "Core LT" in detail and "margin" not in detail


@pytest.mark.skipif(not os.getenv("COREWEAVE_3D_TEST"), reason="requires native desktop")
def test_apply_rerun_and_undo(two_zone, tmp_path, monkeypatch):
    from hashlib import sha256
    import tkinter as tk
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    from oxcart_coreweave import workspace_edit
    from oxcart_coreweave.workspace import receive, snapshot
    from oxcart_coreweave.workspace_evidence import load_baseline, shared_scale
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        app.install_project(decode_project(two_zone()))
        raw = snapshot(app)
        base = tmp_path/"before"
        save(raw, dict(case="extension", setup=P, policy={}), base)
        panel = Panel.load(decode_project(raw), base)
        event = workspace_edit.edit_event(panel.project, sha256(raw).hexdigest(), "A", panel, base)
        editor = receive(app, event)
        editor.cancel()
        assert snapshot(app) == raw and not app.dirty
        editor = receive(app, event)
        editor.value["plies"][0]["angle_deg"] = 90
        editor.apply()
        assert app.dirty and "A, B" in app.notice.get()
        with pytest.raises(ValueError, match="out of date"):
            receive(app, event)
        change = app.workspace_change
        opened = []
        monkeypatch.setattr(workspace_edit, "launch", lambda app, comparison: opened.append(comparison))
        change.solve(app, tmp_path/"after")
        current, previous, schedules = opened[-1]
        new = Panel.load(decode_project(snapshot(app)), current)
        old = load_baseline(new, previous, schedules)
        with pytest.raises(ValueError, match="Baseline schedule"):
            load_baseline(new, current, schedules)
        assert new.report["summary"]["split_n"]["A"] < old.report["summary"]["split_n"]["A"]
        assert shared_scale(new, old)[2] == shared_scale(old, new)[2]
        app.layups["B"]["plies"][0]["angle_deg"] = 0
        with pytest.raises(ValueError, match="changed again"):
            change.restore(app)
        app.layups["B"]["plies"][0]["angle_deg"] = 90
        change.restore(app)
        assert snapshot(app) == raw and not app.dirty
        change.solve(app, tmp_path/"restored")
        restored = Panel.load(decode_project(raw), opened[-1][0])
        assert restored.report == old.report
    finally:
        root.destroy()
