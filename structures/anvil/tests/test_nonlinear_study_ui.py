"""Qt-only report checks and optional real workbench routing, in child processes."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["review", "workbench"])
def test_nonlinear_study_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    environment = os.environ.copy()
    if mode == "workbench":
        if environment.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for nonlinear study workbench acceptance")
        pytest.importorskip("pyvistaqt")
        pytest.importorskip("pyccx")
        display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            environment["DISPLAY"] = display
            environment.pop("PYVISTA_OFF_SCREEN", None)
    else:
        environment["QT_QPA_PLATFORM"] = "offscreen"
    helper = Path(__file__).with_name("qt_nonlinear_study_acceptance.py")
    process = subprocess.run([sys.executable, str(helper), str(tmp_path), mode],
                             env=environment, capture_output=True, text=True, timeout=120)
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert f"nonlinear study {mode} checks passed" in process.stdout
