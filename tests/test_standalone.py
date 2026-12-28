"""Run from outside the repo, with no installed host or solver required."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "structures" / "anvil"
LAUNCHER = ROOT / "run_anvil.py"


def run(tmp_path, *args):
    # Simulate an unrelated installation earlier on the inherited search path.
    (tmp_path / "anvil.py").write_text("raise RuntimeError('wrong ANVIL')", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(LAUNCHER), *args],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_local_version(tmp_path):
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))
    assert run(tmp_path, "--version").strip() == "anvil " + project["project"]["version"]


def test_cli_writes_in_callers_directory(tmp_path):
    from anvil.cases import rectangular_case
    from anvil.io import read_case

    run(tmp_path, "--cli", "demo", "case.json", "--mode", "tension")
    assert read_case(tmp_path / "case.json") == rectangular_case(mode="tension")


def test_desktop_setup_and_prism(tmp_path):
    output = json.loads(run(tmp_path, "--check"))
    assert output["desktops"] == ["SolidWorkbench", "AnvilWorkbench"]
    assert output["vulcan_step_sha256"] == "1219d169b0fa1e384f1a231692b60c99073a0d55bf17ae4d5cba7ee5c0c347cf"
    assert output["extension_m"] == pytest.approx(8e-6, rel=1e-9)
    assert output["displacement_relative_l2"] < 1e-9
    assert output["external_solver_run"] is False
