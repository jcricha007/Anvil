"""Closed VALINOR copies, native process restarts, and study isolation."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

pytest.importorskip("scipy")
from anvil import fitted_study as fs, valinor, valinor_study as store
from anvil.fitted_case import digest
from anvil.fitted_worker import execute
from test_fitted_assembly import fixture, mesh


@pytest.fixture
def solved(tmp_path, monkeypatch):
    try:
        valinor.bridge_path()
    except FileNotFoundError:
        pytest.skip("Build the optional VALINOR bridge first.")
    monkeypatch.setattr(fs, "generate", mesh)
    cfg = fixture(tmp_path/"kit")
    path, pin = fs.prepare(tmp_path/"kit", cfg, tmp_path/"local")
    fs.study(path, solve_pin=pin)
    return path


def test_revision_and_fresh_restore(tmp_path, solved):
    model = Path(__file__).parents[1]/"examples"/"structural-project.json"
    project = tmp_path/"initial.valinor"
    unrelated = valinor.transfer("create", model=model, output=project)
    review = execute(dict(mode="review", directory=str(solved)), print)
    selected = execute(dict(**review, mode="program", study="modes", inputs=dict(count=2)), print)["program"]
    first = tmp_path/"one.valinor"
    a = store.save(solved, first, project=project, expected=unrelated["snapshot"], selected=selected)
    doc = a["document"]
    second = tmp_path/"two.valinor"
    b = store.save(solved, second, project=first, expected=a["snapshot"], document=doc)
    assert b["sequence"] == 1
    index = valinor.transfer("list", project=second)
    assert any(d["id"] == unrelated["document"] and d["sha256"] == unrelated["sha256"] for d in index["documents"])
    assert len([d for d in index["documents"] if d["format"] == store.FORMAT]) == 1
    solved.rename(solved.with_name("moved"))
    out = tmp_path/"recovered"
    env = dict(os.environ, PYTHONPATH=str(Path(fs.__file__).parents[1]))
    subprocess.run([sys.executable, "-m", "anvil.valinor_study", "open", str(second), "--document", doc,
                    "--revision", index["history"][-1]["id"], "--expected", b["snapshot"], "--output", str(out)],
                   cwd=tmp_path, env=env, timeout=240, check=True)
    assert digest(json.loads((out/"selected.json").read_bytes())["data"]) == selected["sha256"]
    assert fs.study(out)["preview"]["sha256"] == review["pin"]
    latest = store.restore(second, tmp_path/"latest", doc, b["snapshot"])
    assert latest["selected"] is None
    with pytest.raises(ValueError, match="changed"):
        store.restore(second, tmp_path/"stale", doc, a["snapshot"])
    assert not (tmp_path/"stale").exists()


def test_cancel_missing_and_wrong_identity(tmp_path, solved, monkeypatch):
    output = tmp_path/"next.valinor"
    with pytest.raises(ValueError, match="changed"):
        store.save(solved, output, pin="0"*64)
    original = store._call
    def interrupt(job):
        original(job)
        raise TimeoutError("Simulated loss of reply")
    monkeypatch.setattr(store, "_call", interrupt)
    with pytest.raises(TimeoutError):
        store.save(solved, output)
    assert not output.exists()
    monkeypatch.setattr(store, "_call", original)
    a = store.save(solved, output)
    def missing(job):
        reply = original(job)
        path = Path(job["Output"])
        item = json.loads((path/"manifest.json").read_bytes())["files"][0]
        (path/item["id"].replace("-", "")).unlink()
        return reply
    monkeypatch.setattr(store, "_call", missing)
    with pytest.raises(ValueError, match="attachment"):
        store.restore(output, tmp_path/"incomplete", a["document"], a["snapshot"])
    assert not (tmp_path/"incomplete").exists()
    (solved/"kit"/"connections.csv").write_text("modified")
    with pytest.raises(ValueError, match="changed"):
        store.save(solved, tmp_path/"edited.valinor")


@pytest.mark.parametrize("path", ["../x", "kit/a/../../y", "kit/foo:bar", "kit/CON", r"kit\file",
                                  "/kit/notes", "pressure/../solution/x", "elsewhere.txt"])
def test_invalid_attachment_path(path):
    with pytest.raises(ValueError):
        store._relative(path)


def test_pressure_attachment_offline(tmp_path, solved, monkeypatch):
    pytest.importorskip("whisper.pressure_exchange")
    import test_pressure_exchange as producer
    raw = producer.MESH.replace(b"1 0 0 1\n", b"0.01 0 0 1\n").replace(b"0 1 0 2\n", b"0 0.01 0 2\n")
    monkeypatch.setattr(producer, "MESH", raw)
    run = producer.source(tmp_path, surface_csv=(
        "Global_Index,x,y,z,Pressure\n0,0,0,0,101325\n1,.01,0,0,101325\n2,0,.01,0,101325\n"))
    settings = fixture(tmp_path/"second-kit").model_dump(mode="json")
    settings.update(supports=[dict(part="A")], flight=dict(markers=["interface"], reference_pa=100325., targets=["B"]))
    path, pin = fs.prepare(tmp_path/"second-kit", settings, tmp_path/"second", pressure_source=run)
    before = fs.study(path, solve_pin=pin)
    project = tmp_path/"pressure.valinor"
    def review(directory):
        baseline = execute(dict(mode="review", directory=str(directory)), print)
        return execute(dict(**baseline, mode="program", study="pressure_balance", inputs={}), print)["program"]
    audit = review(path)
    record = store.save(path, project, selected=audit)
    run.rename(tmp_path/"offline")
    path.rename(tmp_path/"moved")
    restored = store.restore(project, tmp_path/"fresh", record["document"], record["snapshot"])
    assert restored["selected"]["sha256"] == audit["sha256"]
    assert review(tmp_path/"fresh")["sha256"] == audit["sha256"]
    assert fs.study(tmp_path/"fresh")["report"] == before["report"]
