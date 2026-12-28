import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_forced_desktop(tmp_path):
    if os.environ.get("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 for forced-response desktop acceptance")
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_forced_dynamics_acceptance.py")),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert "forced dynamics desktop passed" in result.stdout
