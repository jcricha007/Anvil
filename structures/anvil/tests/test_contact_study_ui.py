import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_contact_study_desktop(tmp_path):
    if os.environ.get("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 for contact desktop acceptance")
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    env = os.environ.copy()
    display = env.pop("ANVIL_QT_TEST_DISPLAY", None)
    if display:
        env["DISPLAY"] = display
        env.pop("PYVISTA_OFF_SCREEN", None)
    p = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_contact_study_acceptance.py")),
            str(tmp_path),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert p.returncode == 0, p.stdout + "\n" + p.stderr
    assert "contact study desktop passed" in p.stdout
