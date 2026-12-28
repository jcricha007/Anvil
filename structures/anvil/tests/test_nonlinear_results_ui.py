"""Separate Qt process: histories always, optional real Qt/VTK routing gate."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["history", "spatial"])
def test_nonlinear_results_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyccx")
    environment = os.environ.copy()
    if mode == "spatial":
        if environment.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for real Qt/VTK result routing acceptance")
        pytest.importorskip("pyvistaqt")
        display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            environment["DISPLAY"] = display
            environment.pop("PYVISTA_OFF_SCREEN", None)
    else:
        environment["QT_QPA_PLATFORM"] = "offscreen"
    helper = Path(__file__).with_name("qt_nonlinear_results_acceptance.py")
    process = subprocess.run([sys.executable, str(helper), str(tmp_path), mode],
                             capture_output=True, text=True, timeout=120, env=environment)
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert f"nonlinear {mode} checks passed" in process.stdout
