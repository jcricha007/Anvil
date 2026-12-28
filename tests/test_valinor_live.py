"""Native workbench tests with a host-side client and disposable project inputs."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from anvil import __version__, valinor
from anvil.valinor_live import Session
from anvil.valinor_models import decode, describe


ROOT = Path(__file__).resolve().parents[1] / "structures/anvil"
EXAMPLES = ROOT / "examples"
FRAME = EXAMPLES / "structural-project.json"
STATIC = ROOT / "tests/fixtures/solid_native/request.json"


def activation(folder, path=FRAME):
    raw = path.read_bytes()
    (folder / "input.json").write_bytes(raw)
    return dict(id=1, action="open", name=path.stem, sha256=hashlib.sha256(raw).hexdigest())


@pytest.fixture
def editor(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    qt = pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("pyvistaqt")
    from anvil.valinor_editor import Editor
    from anvil.solid_qt_ui import SolidWorkbench

    app = qt.QApplication.instance() or qt.QApplication([])
    active = Editor()
    session = Session(tmp_path, lambda action, *args: getattr(active, action)(*args))
    monkeypatch.setattr(SolidWorkbench, "start_job", lambda *a, **kw: pytest.fail("Unexpected solve"))
    monkeypatch.setattr(qt.QMessageBox, "question", lambda *a: qt.QMessageBox.Discard)
    try:
        yield active, session, app
    finally:
        app.removeEventFilter(active)
        active.connected = False
        if active.window:
            active.window.close()
        app.processEvents()


def test_project_edit_and_host_commit(editor, tmp_path):
    try:
        valinor.bridge_path()
    except FileNotFoundError:
        pytest.skip("Build the bridge to check a real project revision.")
    active, live, app = editor
    initial = valinor.transfer("create", model=FRAME, output=tmp_path / "base.valinor")
    document = dict(project=initial["output"], document=initial["document"], expected=initial["snapshot"])
    valinor.transfer("extract", **document, output=tmp_path / "input.json")
    original = decode(FRAME.read_bytes())[1]
    live.handle(dict(id=1, action="open", name="Airframe", sha256=initial["sha256"]))
    app.processEvents()
    assert not live.handle(dict(id=2, action="sync"))["dirty"]
    active.window.name.setText("Updated frame")
    active.request_save()
    update = live.handle(dict(id=3, action="poll"))
    assert update["save"] and update["dirty"] and update["summary"]["cases"] == 4
    with pytest.raises(ValueError, match="acknowledgement"):
        live.handle(dict(id=4, action="ack", sha256=initial["sha256"]))
    with pytest.raises(ValueError, match="Acknowledge"):
        live.handle(dict(id=5, action="freeze"))
    output = tmp_path / "update-3.json"
    assert describe(output.read_bytes()) == update["summary"]
    revised = valinor.transfer("revise", **document, model=output, output=tmp_path / "edited.valinor")
    live.handle(dict(id=6, action="ack", sha256=revised["sha256"]))
    assert not live.handle(dict(id=7, action="sync"))["dirty"]
    assert revised["sequence"] == initial["sequence"] + 1
    reopened = tmp_path / "reopened.json"
    valinor.transfer("extract", project=revised["output"], document=initial["document"],
                     expected=revised["snapshot"], output=reopened)
    model = decode(reopened.read_bytes())[1]
    assert model == original.model_copy(update={"name": "Updated frame"})
    assert (tmp_path / "input.json").read_bytes() == FRAME.read_bytes()
    active.window.reject()
    assert live.handle(dict(id=8, action="freeze"))["close"]
    assert not active.window.isVisible()
    live.handle(dict(id=9, action="resume"))
    assert active.window.isVisible() and not active.close
    live.handle(dict(id=10, action="freeze"))
    assert live.handle(dict(id=11, action="quit"))["quit"]


def test_solid_failure_recovery_and_offline_export(editor, tmp_path, monkeypatch):
    active, session, app = editor
    session.handle(activation(tmp_path, STATIC))
    app.processEvents()
    window = active.window
    window.inputs["E"].setText("66000000000")
    window.busy = True
    with pytest.raises(ValueError, match="active job"):
        session.handle(dict(id=2, action="freeze"))
    window.busy = False
    assert window.isVisible() and not session.frozen
    collision = tmp_path / "update-3.json"
    collision.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        session.handle(dict(id=3, action="freeze"))
    assert window.isVisible() and collision.read_bytes() == b"existing"
    update = session.handle(dict(id=4, action="freeze"))
    assert session.pending == update["summary"]["sha256"]
    assert not window.isVisible()
    with pytest.raises(ValueError):
        session.handle(dict(id=5, action="quit"))
    session.serve(io.BytesIO(b""), io.BytesIO())
    assert window.isVisible() and not active.connected
    from PySide6.QtWidgets import QFileDialog
    saved = tmp_path / "recovered.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(saved), ""))
    window.save_model()
    restored = decode(saved.read_bytes())[1]
    assert restored.material.young_modulus_pa == 66e9
    assert restored == decode((tmp_path / "update-4.json").read_bytes())[1]


def test_invalid_input_does_not_replace_the_project(editor, tmp_path):
    active, session, app = editor
    session.handle(activation(tmp_path))
    active.window.factors.setText("unfinished")
    with pytest.raises(ValueError):
        session.handle(dict(id=2, action="freeze"))
    assert active.window.isVisible() and not session.frozen and not session.pending
    assert not list(tmp_path.glob("update-*.json"))


def test_no_activation_with_bad_model_or_wrong_order(tmp_path):
    def forbidden(*args):
        pytest.fail("A desktop was started")

    request = activation(tmp_path)
    session = Session(tmp_path, forbidden)
    with pytest.raises(ValueError, match="Out-of-order"):
        session.handle(dict(request, id=2))
    with pytest.raises(ValueError, match="changed"):
        session.handle(dict(request, sha256="0" * 64))
    with pytest.raises(ValueError, match="No model"):
        session.handle(dict(id=2, action="sync"))
    with pytest.raises(ValueError, match="project browser"):
        Session(tmp_path, forbidden).handle(activation(tmp_path, EXAMPLES / "tension.json"))


def test_invalid_framing_disconnects_without_open(tmp_path):
    calls = []
    live = Session(tmp_path, lambda *args: calls.append(args))
    live.serve(io.BytesIO(b"{" * 9000), io.BytesIO())
    assert calls == [("disconnect",)]


def test_staged_binding_rejects_changed_runtime(tmp_path):
    value = os.environ.get("ANVIL_TEST_STAGE")
    if not value:
        pytest.skip("Set ANVIL_TEST_STAGE to a locally staged development folder.")
    folder = Path(value)
    for item in folder.iterdir():
        if item.is_file():
            shutil.copyfile(item, tmp_path / item.name)
    binding = tmp_path / "python.json"
    metadata = json.loads(binding.read_bytes())
    metadata["Sha256"] = "0" * 64
    binding.write_text(json.dumps(metadata), encoding="utf-8")
    result = subprocess.run([str(tmp_path / "AnvilBridge.exe"), "--probe"],
                            cwd=tmp_path, capture_output=True, timeout=10)
    assert result.returncode != 0 and b"executable changed" in result.stderr


@pytest.mark.parametrize("path", [
    FRAME, STATIC, EXAMPLES / "modal-solid.json", EXAMPLES / "buckling-solid.json",
    ROOT / "tests/fixtures/nonlinear_native/elastic/request.json",
])
def test_staged_desktop_lifecycle(tmp_path, path):
    value = os.environ.get("ANVIL_TEST_STAGE")
    if not value:
        pytest.skip("Set ANVIL_TEST_STAGE to a locally staged development folder.")
    folder = Path(value)
    assert folder.is_absolute()
    assert not list(folder.rglob("*.pdb"))
    executable = folder / "AnvilBridge.exe"
    if path == FRAME:
        probe = subprocess.run([str(executable), "--probe"], cwd=tmp_path, timeout=90, capture_output=True)
        assert probe.returncode == 0, probe.stderr
        assert probe.stdout.decode().strip() == "anvil.fea " + __version__
    actions = ["poll", "focus", "sync", "freeze", "resume", "freeze", "quit"]
    messages = [activation(tmp_path, path)] + [dict(id=i, action=a) for i, a in enumerate(actions, 2)]
    data = b"".join(json.dumps(message).encode() + b"\n" for message in messages)
    result = subprocess.run([str(executable), "--workbench"], cwd=tmp_path, input=data,
                            capture_output=True, timeout=75, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stderr
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert [r["id"] for r in replies] == list(range(1, 9))
    assert not any("error" in r or r.get("dirty") for r in replies)
    assert replies[0]["summary"] == describe(path.read_bytes())
    assert replies[-1]["quit"] and not list(tmp_path.glob("update-*"))
