"""Exercise the run-open transaction without creating an OpenGL viewport."""

import os
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyvistaqt")
from PySide6 import QtWidgets as Qt

from anvil.solid_qt_ui import SolidWorkbench
from test_solids import archive, case


@pytest.fixture
def workbench(monkeypatch):
    if not any(os.getenv(name) for name in ("QT_QPA_PLATFORM", "DISPLAY", "WAYLAND_DISPLAY")):
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = Qt.QApplication.instance() or Qt.QApplication([])
    selector = Qt.QComboBox()
    selector.addItems(["Static", "Nonlinear static"])
    selector.setCurrentText("Nonlinear static")
    prior = object()
    errors = []
    workbench = SimpleNamespace(
        inputs={"analysis": selector}, loaded=prior, error=errors.append
    )
    workbench.load_review = lambda value: setattr(workbench, "loaded", value)

    def open_run(path):
        monkeypatch.setattr(Qt.QFileDialog, "getExistingDirectory", lambda *_: str(path))
        SolidWorkbench.open_run(workbench)
        app.processEvents()

    return workbench, selector, prior, errors, open_run


def test_rejected_solid_archive_preserves_open_review(tmp_path, workbench):
    w, selector, prior, errors, open_run = workbench
    (tmp_path / "run.json").write_text('{"kind":"solid_run"}', encoding="utf-8")
    open_run(tmp_path)
    assert len(errors) == 1 and "Unsupported solid archive schema" in str(errors[0])
    assert w.loaded is prior
    assert selector.currentText() == "Nonlinear static"


@pytest.mark.parametrize(
    ("manifest", "expected"),
    [
        (b"[]", "expected a JSON object"),
        (b" " * (512 * 1024 + 1), "oversized"),
    ],
    ids=["non-object-manifest", "oversized-manifest"],
)
def test_bad_run_manifest_preserves_open_review(tmp_path, workbench, manifest, expected):
    w, selector, prior, errors, open_run = workbench
    (tmp_path / "run.json").write_bytes(manifest)
    open_run(tmp_path)
    assert len(errors) == 1 and expected in str(errors[0])
    assert w.loaded is prior
    assert selector.currentText() == "Nonlinear static"


def test_verified_solid_archive_switches_to_static(tmp_path, workbench, case):
    w, selector, prior, errors, open_run = workbench
    root = archive(tmp_path, case)
    open_run(root)
    assert not errors
    assert selector.currentText() == "Static"
    assert w.loaded["directory"] == root
    assert w.loaded["case"] == case


def test_cancelled_archive_picker_preserves_open_review(workbench):
    w, selector, prior, errors, open_run = workbench
    open_run("")
    assert not errors
    assert w.loaded is prior
    assert selector.currentText() == "Nonlinear static"
