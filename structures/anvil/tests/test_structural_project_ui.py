import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["controls", "workbench"])
def test_structural_project_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    pytest.importorskip("matplotlib")
    pytest.importorskip("pyvista")
    env = os.environ.copy()
    if mode == "controls":
        env["QT_QPA_PLATFORM"] = "offscreen"
    else:
        if env.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for structural desktop routing")
        pytest.importorskip("pyvistaqt")
        display = env.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            env["DISPLAY"] = display
            env.pop("PYVISTA_OFF_SCREEN", None)
    p = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_structural_project_acceptance.py")),
            str(tmp_path),
            mode,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert p.returncode == 0, p.stdout + "\n" + p.stderr
    assert f"structural {mode} checks passed" in p.stdout
