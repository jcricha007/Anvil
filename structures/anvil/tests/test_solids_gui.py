"""Withdrawn Tk 3D workflows; real jobs are exercised separately in native acceptance."""

import time
from pathlib import Path
import pytest
from test_solids import case, archive


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk display unavailable; run 3D desktop acceptance on Windows")
    from anvil.solid_ui import SolidDialog, messagebox

    root.withdraw()
    errors = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        messagebox, "showerror", lambda title, text, **kw: errors.append(text)
    )
    app = SolidDialog(root)
    yield root, app, errors
    root.destroy()


def wait(root, app):
    deadline = time.monotonic() + 20
    while app.busy and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    assert not app.busy


def test_setup_invalidates_result_and_worker_error_returns_to_ui(
    desktop, case, monkeypatch
):
    root, app, errors = desktop
    app._mesh_ready(case.mesh)
    app.values["support"].set("face_1")
    app.values["load"].set("face_3")
    app.apply_setup()
    assert app.case is not None
    assert errors == []
    app.loaded = {"old": True}
    app.values["fz"].set("-200")
    app.apply_setup()
    assert app.loaded is None
    from anvil import calculix

    def failed(*args, **kwargs):
        raise RuntimeError("Native diagnostic folder preserved")

    monkeypatch.setattr(calculix, "solve_solid", failed)
    app.solve()
    wait(root, app)
    assert "Native diagnostic" in errors[-1]


def test_open_review_save_csv_and_vtu(desktop, case, monkeypatch, tmp_path):
    root, app, errors = desktop
    from anvil.solid_ui import filedialog

    path = archive(tmp_path, case)
    monkeypatch.setattr(filedialog, "askdirectory", lambda **kw: str(path))
    app.open_run()
    assert app.loaded["result"]["passed"]
    assert "unaveraged IP" in app.summary.get("1.0", "end")
    monkeypatch.setattr(
        filedialog, "asksaveasfilename", lambda **kw: str(tmp_path / "model.json")
    )
    app.save_case()
    assert (tmp_path / "model.json").exists()
    monkeypatch.setattr(
        filedialog, "askdirectory", lambda **kw: str(tmp_path / "exports")
    )
    app.csv()
    assert list((tmp_path / "exports").glob("*/nodes.csv"))
    assert errors == []
