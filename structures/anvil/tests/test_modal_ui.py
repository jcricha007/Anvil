import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["review", "workbench"])
def test_modal_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    pytest.importorskip("scipy")
    environment = os.environ.copy()
    if mode == "review":
        environment["QT_QPA_PLATFORM"] = "offscreen"
    else:
        if environment.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for modal desktop routing")
        pytest.importorskip("pyvistaqt")
        display = environment.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            environment["DISPLAY"] = display
            environment.pop("PYVISTA_OFF_SCREEN", None)
    process = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_modal_acceptance.py")),
            str(tmp_path),
            mode,
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert f"modal {mode} checks passed" in process.stdout
