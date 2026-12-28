"""Build identification works before optional command/desktop initialization."""
import os
import sys
from pathlib import Path
import subprocess

from anvil import __version__


def test_version_is_available_without_initializing_optional_ui():
    script = """import sys
from anvil.cli import main
for module in ('tkinter', 'PySide6', 'anvil.engineering_cli'):
    sys.modules[module] = None
main(['--version'])
"""
    result = subprocess.run([sys.executable, "-c", script], env={
        **os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src"),
    }, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"anvil {__version__}"
