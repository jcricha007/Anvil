from copy import deepcopy
import sys
import tkinter as tk
from unittest.mock import patch

from test_coreweave_review import skin
from anvil.composite_laminate_archives import save_laminate_run


def test_return_viewer(skin, tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from oxcart_coreweave.anvil_review import match, replay, open_review, table_data
    from oxcart_coreweave.geometry_project import read_project
    from oxcart_coreweave.geometry_workbench import GeometryWorkbench
    root = Path(__file__).resolve().parents[3]
    monkeypatch.setenv("PYTHONPATH", str(root/"structures/anvil/src"))
    project = read_project(root/"software/coreweave/examples/planar_skin.cwgeom")
    folder = save_laminate_run(skin, tmp_path)
    record = replay(folder, sys.executable)
    assert match(project, record)[0] == 'Skin'
    assert len(table_data(record)[1]) == 16
    assert match(project, record, 'changed')[0] is None
    assert match(project, dict(record, variant=True))[0] is None
    changed = deepcopy(project)
    changed.layups['Skin']['plies'][0]['angle_deg'] = 7
    assert match(changed, record)[0] is None
    for mapping in (project.layups, project.identities, project.frames):
        mapping['Outer'] = mapping.pop('Skin')
    project.zones[1] = 'Outer'
    assert match(project, record)[0] == 'Outer'
    window = tk.Tk()
    window.withdraw()
    try:
        app = GeometryWorkbench(window)
        app.install_project(project)
        app.dirty = True
        app.review_history.append((folder, record))
        viewer = open_review(app)
        viewer.update_idletasks()
        assert viewer.winfo_exists() and app.dirty
        viewer.destroy()
    finally:
        window.destroy()
