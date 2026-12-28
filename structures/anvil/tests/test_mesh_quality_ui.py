import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_mesh_quality_controls(tmp_path):
    if os.environ.get("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 to exercise the mesh quality viewport")
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    env = os.environ.copy()
    display = env.pop("ANVIL_QT_TEST_DISPLAY", None)
    if display:
        env["DISPLAY"] = display
        env.pop("PYVISTA_OFF_SCREEN", None)
    proc = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_mesh_quality_acceptance.py")),
            str(tmp_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "mesh quality controls passed" in proc.stdout
