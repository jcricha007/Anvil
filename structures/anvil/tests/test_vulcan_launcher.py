"""PowerShell dependency routing only; no mesher, solver, or viewer is launched."""

import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


POWERSHELL = shutil.which("powershell")
SCRIPT = Path(__file__).parents[1] / "scripts" / "Validate-ANVIL-Vulcan.ps1"


def launch(tmp_path, *, no_view, missing_su2=False):
    if POWERSHELL is None:
        pytest.skip("PowerShell launcher test requires Windows PowerShell")
    blocker = tmp_path / "blocked-gui"
    blocker.mkdir()
    (blocker / "sitecustomize.py").write_text(
        """import builtins
real_import = builtins.__import__
def guarded(name, globals=None, locals=None, fromlist=(), level=0):
    if name.startswith(('PySide6', 'pyvista')):
        raise ModuleNotFoundError('test blocked GUI dependency: ' + name)
    return real_import(name, globals, locals, fromlist, level)
builtins.__import__ = guarded
""",
        encoding="utf-8",
    )
    step = tmp_path / "source.step"
    step.write_bytes(b"test preflight path only")
    su2 = tmp_path / ("missing-su2.exe" if missing_su2 else "SU2_CFD.exe")
    calculix = tmp_path / "ccx_static.exe"
    if not missing_su2:
        su2.write_bytes(b"")
    calculix.write_bytes(b"")
    command = [
        POWERSHELL,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(SCRIPT),
        "-Python",
        sys.executable,
        "-Step",
        str(step),
        "-Output",
        str(tmp_path / "unused-output"),
        "-SU2",
        str(su2),
        "-Calculix",
        str(calculix),
        "-PreflightOnly",
    ]
    if no_view:
        command.append("-NoView")
    environment = dict(os.environ, PYTHONPATH=str(blocker))
    return subprocess.run(command, capture_output=True, text=True, timeout=30, env=environment)


def test_no_view_preflight_does_not_require_gui_dependencies(tmp_path):
    result = launch(tmp_path, no_view=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS: non-view native dependency preflight." in result.stdout
    assert not (tmp_path / "unused-output").exists()


def test_view_preflight_still_requires_gui_dependencies(tmp_path):
    result = launch(tmp_path, no_view=False)
    assert result.returncode != 0
    assert "test blocked GUI dependency" in result.stderr
    assert "Python dependency preflight failed" in result.stderr


def test_no_view_still_requires_native_solver_paths(tmp_path):
    result = launch(tmp_path, no_view=True, missing_su2=True)
    assert result.returncode != 0
    assert "Cannot find SU2_CFD" in result.stderr
