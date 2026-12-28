import pytest
from test_coreweave_panel import two_zone


def test_rerun_button(tmp_path, monkeypatch, two_zone):
    import tkinter as tk
    from anvil.coreweave_analysis import receipt, save
    from oxcart_coreweave import panel_study
    from oxcart_coreweave.analysis_study import Study
    from oxcart_coreweave.geometry_project import decode_project
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    from test_coreweave_panel import P
    base = tmp_path/"base"
    save(two_zone(), dict(case="extension", setup=P, policy={}), base/"run")
    study = Study(base/"study.cwstudy")
    study.add(base/"run", receipt(base/"run"), "extension")
    study.save()
    root = tk.Tk()
    root.withdraw()
    try:
        app = GeometryWorkbench(root)
        app.install_project(decode_project(two_zone(angles=(90,0))))
        ui = panel_study.PanelStudy(app, study.path)
        monkeypatch.setattr(panel_study.filedialog, "asksaveasfilename", lambda **k: str(tmp_path/"new"))
        monkeypatch.setattr(panel_study.messagebox, "askokcancel", lambda *a, **k: True)
        opened = []
        monkeypatch.setattr(panel_study, "launch", lambda app, comparison: opened.append(comparison))
        ui.batch()
        new, old = opened[0]["studies"]
        assert Study(new).active(receipt)[0][1]["summary"]["split_n"]["A"] == pytest.approx(50.)
        assert Study(old).original == study.original
    finally:
        root.destroy()
