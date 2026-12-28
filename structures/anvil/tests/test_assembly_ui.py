"""Read-only Qt table checks and opt-in real Qt/VTK/worker routing."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["review", "spatial", "workbench"])
def test_assembly_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyccx")
    environment = os.environ.copy()
    if mode == "review":
        environment["QT_QPA_PLATFORM"] = "offscreen"
    else:
        if environment.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for assembly desktop routing")
        pytest.importorskip("pyvistaqt")
        display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            environment["DISPLAY"] = display
            environment.pop("PYVISTA_OFF_SCREEN", None)
    helper = Path(__file__).with_name("qt_assembly_acceptance.py")
    process = subprocess.run([sys.executable, str(helper), str(tmp_path), mode],
        env=environment, capture_output=True, text=True, timeout=120)
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert f"assembly {mode} checks passed" in process.stdout
