import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.mark.parametrize("mode", ["review", "workbench"])
def test_prestressed_desktop(tmp_path, mode):
    pytest.importorskip("PySide6")
    pytest.importorskip("scipy")
    env = os.environ.copy()
    if mode == "review":
        env["QT_QPA_PLATFORM"] = "offscreen"
    else:
        if env.get("ANVIL_QT_TEST") != "1":
            pytest.skip("Set ANVIL_QT_TEST=1 for prestressed desktop routing")
        pytest.importorskip("pyvistaqt")
        display = env.pop("ANVIL_QT_TEST_DISPLAY", None)
        if display:
            env["DISPLAY"] = display
            env.pop("PYVISTA_OFF_SCREEN", None)
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_prestressed_acceptance.py")),
            str(tmp_path),
            mode,
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert f"prestressed {mode} checks passed" in result.stdout
