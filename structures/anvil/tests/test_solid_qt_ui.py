"""Opt-in embedded 3D desktop acceptance in its own event-loop process."""

import os, subprocess, sys, json
from pathlib import Path
import pytest


@pytest.mark.skipif(
    os.environ.get("ANVIL_QT_TEST") != "1",
    reason="Set ANVIL_QT_TEST=1 with workbench3d and a desktop display for Qt/VTK acceptance",
)
def test_embedded_3d_workbench_select_assign_solve_review(tmp_path):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    helper = Path(__file__).with_name("qt_workbench_acceptance.py")
    # Linux acceptance can give just the isolated desktop child a display,
    # keeping the parent pytest process and other GUI frameworks headless.
    environment = os.environ.copy()
    display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
    if display:
        environment["DISPLAY"] = display
        environment.pop("PYVISTA_OFF_SCREEN", None)
    process = subprocess.run(
        [sys.executable, str(helper), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=900,
        env=environment,
    )
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    marker = tmp_path / "desktop-acceptance-complete.json"
    assert marker.is_file(), (
        "Desktop child exited before completing acceptance.\n"
        + process.stdout
        + "\n"
        + process.stderr
    )
    assert json.loads(marker.read_text(encoding="utf-8")) == {"status": "complete"}


def test_3d_launcher_keeps_qt_out_of_headless_imports(monkeypatch):
    from anvil import solid_desktop

    calls = []
    monkeypatch.setattr(
        solid_desktop,
        "version",
        lambda name: {
            "PySide6-Essentials": "6.10.2",
            "pyvistaqt": "0.13.1",
            "pyvista": "0.49.1",
            "vtk": "9.7.1",
        }[name],
    )
    monkeypatch.setattr(
        solid_desktop.subprocess,
        "Popen",
        lambda argv, **kwargs: calls.append((argv, kwargs)),
    )
    solid_desktop.launch_workbench()
    assert calls[0][0] == [sys.executable, "-m", "anvil.solid_qt_ui"]
    assert calls[0][1]["shell"] is False
