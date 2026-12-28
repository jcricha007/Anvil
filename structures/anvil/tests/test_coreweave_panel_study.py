import shutil
import pytest
from anvil.coreweave_analysis import receipt, save
from test_coreweave_panel import P, two_zone


def test_panel_record_and_relocation(tmp_path, two_zone):
    from oxcart_coreweave.analysis_study import Study
    root = tmp_path/"original"
    root.mkdir()
    study = Study(root/"skin.cwstudy")
    keys = []
    for i, angles in enumerate([(0, 90), (90, 0)]):
        folder = root/str(i)
        save(two_zone(angles=angles), dict(setup=P, case="pull", policy={}), folder)
        record = receipt(folder)
        assert len(record["schedule"]) == 2
        key = study.add(folder, record, "pull", next(iter(study.data["cases"]), None))
        keys.append(key)
    assert study.active(receipt)[0][1]["study_revision"] == keys[0]
    study.choose(keys[1])
    study.save()
    moved = tmp_path/"moved"
    shutil.copytree(root, moved)
    restored = Study(moved/"skin.cwstudy")
    assert restored.active(receipt)[0][1]["study_revision"] == keys[1]
    with pytest.raises(ValueError, match="changed"):
        restored.checked(keys[0], receipt, moved/"1")
    (moved/"1").rename(moved/"new")
    restored.checked(keys[1], receipt, moved/"new")
    restored.save()
    (moved/"new"/"request.json").write_text("{}")
    with pytest.raises(ValueError):
        restored.active(receipt)


def test_author_and_reopen(two_zone, tmp_path, monkeypatch):
    import tkinter as tk
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    from oxcart_coreweave.geometry_project import decode_project
    from oxcart_coreweave import panel_study
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        app.install_project(decode_project(two_zone()))
        app.select_faces({1, 2})
        path = tmp_path/"pull.cwstudy"
        ui = panel_study.PanelStudy(app, path)
        monkeypatch.setattr(panel_study.messagebox, "askokcancel", lambda *a, **k: False)
        ui.solve(False)
        assert not path.exists()
        monkeypatch.setattr(panel_study.messagebox, "askokcancel", lambda *a, **k: True)
        ui.solve(False)
        first = ui.key()
        assert ui.study.active(receipt)[0][1]["summary"]["split_n"]["A"] == pytest.approx(600)
        app.install_project(decode_project(two_zone(angles=(90, 0))))
        ui.solve(True)
        assert ui.key() != first
        ui.choose()
        again = panel_study.PanelStudy(app, path)
        assert again.study.active(receipt)[0][1]["summary"]["split_n"]["A"] == pytest.approx(50)
        opened = []
        monkeypatch.setattr(panel_study, "launch", lambda app, comparison: opened.append(comparison))
        again.runs.selection_set(again.keys.index(first))
        again.open()
        assert opened and app.layups["A"]["plies"][0]["angle_deg"] == 0
    finally:
        root.destroy()
