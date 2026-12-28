"""Windows native I/O isolation without weakening archival or physical checks."""

from pathlib import Path
import os
import pytest
from anvil.calculix import _native_workspace
from anvil.models import SolveError


def test_short_workspace_copies_success_and_removes_only_own_job(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    sentinel = runtime / "existing.txt"
    sentinel.write_text("keep")
    monkeypatch.setenv("ANVIL_CALCULIX_WORK_ROOT", str(runtime))
    archive = tmp_path / "archive"
    archive.mkdir()
    report = {}
    with _native_workspace(archive, report, short_path=True) as work:
        assert work != archive
        (work / "model.inp").write_bytes(b"*HEADING\n")
        (work / "solve.stdout.log").write_bytes(b"Job finished\n")
    assert (archive / "model.inp").read_bytes() == b"*HEADING\n"
    assert (archive / "solve.stdout.log").read_bytes() == b"Job finished\n"
    assert not work.exists()
    assert sentinel.read_text() == "keep"


def test_failed_native_process_still_archives_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setenv("ANVIL_CALCULIX_WORK_ROOT", str(tmp_path / "runtime"))
    archive = tmp_path / "archive"
    archive.mkdir()
    report = {}
    with pytest.raises(SolveError, match="status 2"):
        with _native_workspace(archive, report, short_path=True) as work:
            (work / "solve.stderr.log").write_text(
                "native file open failed", encoding="ascii"
            )
            raise SolveError("CalculiX solve exited with status 2.")
    assert "file open failed" in (archive / "solve.stderr.log").read_text()
    assert not work.exists()


def test_failed_archive_copy_retains_execution_directory(tmp_path, monkeypatch):
    from anvil import native_workspace

    monkeypatch.setenv("ANVIL_CALCULIX_WORK_ROOT", str(tmp_path / "runtime"))
    archive = tmp_path / "archive"
    archive.mkdir()
    report = {}

    def failed(*a, **kw):
        raise OSError("archive unavailable")

    monkeypatch.setattr(native_workspace.shutil, "copyfile", failed)
    with pytest.raises(OSError, match="archive unavailable"):
        with _native_workspace(archive, report, short_path=True) as work:
            (work / "model.inp").write_text("input")
    assert Path(report["retained_native_work_directory"]) == work
    assert (work / "model.inp").read_text() == "input"
