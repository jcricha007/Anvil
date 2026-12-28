from importlib.metadata import PackageNotFoundError
from unittest.mock import Mock

import pytest

from anvil import solid_desktop
from anvil.models import CaseError


def test_launcher_reports_all_failed_checks_in_one_attempt(monkeypatch):
    installed = {"PySide6-Essentials": "6.10.2", "pyvista": "0.49.0"}
    def version(package):
        if package not in installed:
            raise PackageNotFoundError(package)
        return installed[package]
    calls = Mock()
    monkeypatch.setattr(solid_desktop, "version", version)
    monkeypatch.setattr(solid_desktop.subprocess, "Popen", calls)
    with pytest.raises(CaseError) as exc:
        solid_desktop.launch_workbench()
    detail = str(exc.value)
    assert "pyvistaqt==0.13.1 (missing)" in detail
    assert "pyvista==0.49.1 (installed 0.49.0)" in detail
    assert "vtk==9.7.1 (missing)" in detail
    assert "PySide6-Essentials" not in detail
    assert solid_desktop.sys.executable in detail
    assert ".[workbench3d]" in detail
    calls.assert_not_called()


def test_launcher_exposes_process_creation_error_as_actionable_diagnostic(monkeypatch):
    monkeypatch.setattr(solid_desktop, "version", lambda package: {
        "PySide6-Essentials": "6.10.2", "pyvistaqt": "0.13.1",
        "pyvista": "0.49.1", "vtk": "9.7.1",
    }[package])
    spawn = Mock(side_effect=OSError("permission denied"))
    monkeypatch.setattr(solid_desktop.subprocess, "Popen", spawn)
    with pytest.raises(CaseError, match="permission denied") as exc:
        solid_desktop.launch_workbench()
    assert solid_desktop.sys.executable in str(exc.value)
    assert isinstance(exc.value.__cause__, OSError)
    spawn.assert_called_once_with(
        [solid_desktop.sys.executable, "-m", "anvil.solid_qt_ui"],
        stdin=solid_desktop.subprocess.DEVNULL, shell=False,
    )
