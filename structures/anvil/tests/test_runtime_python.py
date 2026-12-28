"""Runtime selection must preserve a virtual environment's interpreter path."""

import json
import os
from pathlib import Path
import subprocess
import sys
import venv

import pytest

from anvil.coupling import runtime_python
from anvil.models import CaseError


@pytest.mark.skipif(os.name == "nt", reason="POSIX virtual environments use interpreter symlinks")
@pytest.mark.parametrize("selection", ["explicit", "environment", "host"])
def test_runtime_python_preserves_virtual_environment(tmp_path, monkeypatch, selection):
    root = tmp_path / "isolated-runtime"
    venv.EnvBuilder(with_pip=False, symlinks=True).create(root)
    interpreter = root / "bin" / "python"
    assert interpreter.is_symlink()
    monkeypatch.delenv("ANVIL_PRECICE_PYTHON", raising=False)
    if selection == "explicit":
        monkeypatch.chdir(tmp_path)
        selected = runtime_python(Path("isolated-runtime/bin/python"))
    elif selection == "environment":
        monkeypatch.setenv("ANVIL_PRECICE_PYTHON", str(interpreter))
        selected = runtime_python()
    else:
        monkeypatch.setattr(sys, "executable", str(interpreter))
        selected = runtime_python()
    assert selected == interpreter
    completed = subprocess.run(
        [str(selected), "-I", "-c", "import json, sys; print(json.dumps(sys.prefix))"],
        check=True, capture_output=True, text=True,
    )
    assert Path(json.loads(completed.stdout)) == root


def test_runtime_python_still_rejects_missing_executable(tmp_path):
    with pytest.raises(FileNotFoundError):
        runtime_python(tmp_path / "missing-python")


def test_runtime_python_still_rejects_directory(tmp_path):
    with pytest.raises(CaseError):
        runtime_python(tmp_path)
