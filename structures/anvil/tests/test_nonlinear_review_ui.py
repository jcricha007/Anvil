"""Isolated Qt-only dialog exercise; no display, VTK or native solver required."""

import os
from pathlib import Path
import subprocess
import sys
import pytest


def test_nonlinear_review_dialog(tmp_path):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyccx")
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    helper = Path(__file__).with_name("qt_nonlinear_review_acceptance.py")
    process = subprocess.run([sys.executable, str(helper), str(tmp_path)],
                             env=env, capture_output=True, text=True, timeout=120)
    assert process.returncode == 0, process.stdout + "\n" + process.stderr
    assert "nonlinear review dialog checks passed" in process.stdout
