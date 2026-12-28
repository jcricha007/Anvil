"""Separate Qt processes avoid mixing the Tk and Qt event loops in pytest."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["settings", "workbench"])
def test_nonlinear_desktop_workflow(tmp_path, mode):
    pytest.importorskip("PySide6")
    if mode == "workbench":
        if os.environ.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 with a display for Qt/VTK workflow acceptance")
        pytest.importorskip("pyvistaqt")
        pytest.importorskip("pyccx")
    environment = os.environ.copy()
    if mode == "settings":
        environment["QT_QPA_PLATFORM"] = "offscreen"
    else:
        display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            environment["DISPLAY"] = display
            environment.pop("PYVISTA_OFF_SCREEN", None)
    helper = Path(__file__).with_name("qt_nonlinear_workflow_acceptance.py")
    process = subprocess.run([sys.executable, str(helper), str(tmp_path), mode],
                             capture_output=True, text=True, timeout=120, env=environment)
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert f"nonlinear {mode} checks passed" in process.stdout
