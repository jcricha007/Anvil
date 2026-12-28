"""Regression evidence must not turn missing/partial/failed runs into a pass."""
import importlib.util
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location("host_regression", Path(__file__).parents[1] / "scripts" / "Test-HostRegression.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    (root / "pyproject.toml").write_text("[project]\nname='fixture'\n")
    (root / "src").mkdir()
    (root / "src" / "model.py").write_text("x = 1\n")
    return root


def fake_execution(monkeypatch, root, xml, code=0, change=False, timeout=False):
    def execute(command, **kwargs):
        if command[0] == "git":
            return SimpleNamespace(returncode=0, stdout="abc123\n" if "rev-parse" in command else "")
        assert command[1:3] == ["-m", "pytest"]
        assert "PYTEST_ADDOPTS" not in kwargs["env"]
        assert kwargs["env"]["PYTHONPATH"] == str((root / "src").resolve())
        if timeout:
            raise subprocess.TimeoutExpired(command, 1)
        if xml is not None:
            Path(next(arg.split("=", 1)[1] for arg in command if arg.startswith("--junitxml="))).write_text(xml)
        if change:
            (root / "src" / "model.py").write_text("x = 2\n")
        return SimpleNamespace(returncode=code)
    monkeypatch.setattr(runner.subprocess, "run", execute)
    monkeypatch.setattr(runner.importlib, "import_module", lambda name: SimpleNamespace(__version__="test"))
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nonexistent")


GOOD = '<testsuites><testsuite tests="2" errors="0"><testcase name="pass"/><testcase name="native"><skipped message="Requires solver"/></testcase></testsuite></testsuites>'


def test_pass_retains_skips_and_source_binding(monkeypatch, root, tmp_path):
    fake_execution(monkeypatch, root, GOOD)
    report = runner.run(root, tmp_path / "evidence")
    assert report["status"] == "host_regression_passed"
    assert report["results"]["passed"] == 1
    assert report["results"]["skipped"] == 1
    assert report["results"]["skip_reasons"][0]["reason"] == "Requires solver"
    assert report["native_qualification_claimed"] is False
    assert report["source_unchanged"] is True
    assert len(report["source_files"]["src/model.py"]) == 64
    saved = json.loads((tmp_path / "evidence" / "regression-summary.json").read_text())
    assert saved == report


@pytest.mark.parametrize("xml,code,change,timeout", [
    (GOOD, 1, False, False),
    (GOOD, 0, True, False),
    (None, 0, False, False),
    ("malformed", 0, False, False),
    ('<testsuites><testsuite/></testsuites>', 0, False, False),
    ('<testsuite><testcase><skipped/></testcase></testsuite>', 0, False, False),
    ('<testsuite><testcase><failure/></testcase><testcase/></testsuite>', 0, False, False),
    ('<testsuite errors="1"><testcase/></testsuite>', 0, False, False),
    ('<testsuite failures="1"><testcase/></testsuite>', 0, False, False),
    ('<testsuite tests="2"><testcase/></testsuite>', 0, False, False),
    (None, 0, False, True),
])
def test_incomplete_or_failed_evidence_never_passes(monkeypatch, root, tmp_path, xml, code, change, timeout):
    fake_execution(monkeypatch, root, xml, code, change, timeout)
    assert runner.run(root, tmp_path / "evidence")["status"] == "failed"
    assert (tmp_path / "evidence" / "regression-summary.json").is_file()


def test_existing_evidence_untouched(root, tmp_path):
    output = tmp_path / "evidence"
    output.mkdir()
    (output / "regression-summary.json").write_text("original")
    with pytest.raises(FileExistsError):
        runner.run(root, output)
    assert (output / "regression-summary.json").read_text() == "original"


def test_missing_dependency_recorded(monkeypatch, root, tmp_path):
    fake_execution(monkeypatch, root, GOOD)
    def missing(name):
        raise ImportError("missing " + name)
    monkeypatch.setattr(runner.importlib, "import_module", missing)
    result = runner.run(root, tmp_path / "evidence")
    assert result["status"] == "failed"
    assert "ImportError" in result["error"]
    assert not (tmp_path / "evidence" / "pytest.xml").exists()


def test_inventory_excludes_generated_python_cache(root):
    first = runner.source_inventory(root)
    cache = root / "src" / "__pycache__"
    cache.mkdir()
    (cache / "model.pyc").write_bytes(b"cache")
    assert runner.source_inventory(root) == first


def test_git_unavailable_still_runs_hash_bound_suite(monkeypatch, root, tmp_path):
    fake_execution(monkeypatch, root, GOOD)
    execute = runner.subprocess.run
    def without_git(command, **kwargs):
        if command[0] == "git":
            raise FileNotFoundError("git")
        return execute(command, **kwargs)
    monkeypatch.setattr(runner.subprocess, "run", without_git)
    result = runner.run(root, tmp_path / "evidence")
    assert result["status"] == "host_regression_passed"
    assert result["commit"] is None and result["working_tree"] is None
    assert result["source_unchanged"]
