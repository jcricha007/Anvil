import os
import subprocess
import sys
from pathlib import Path
import pytest


def test_transient_desktop(tmp_path):
    if os.environ.get("ANVIL_QT_TEST") != "1":
        pytest.skip("Set ANVIL_QT_TEST=1 for transient desktop acceptance")
    pytest.importorskip("PySide6")
    pytest.importorskip("pyvistaqt")
    p = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("qt_transient_thermal_acceptance.py")),
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert p.returncode == 0, p.stdout + "\n" + p.stderr
    assert "transient thermal desktop passed" in p.stdout
