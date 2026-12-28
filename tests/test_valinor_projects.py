"""Native model validation and Windows exchange with the real VALINOR library."""

import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from anvil import valinor as api
from anvil.valinor_models import describe


ROOT = Path(__file__).resolve().parents[1] / "structures/anvil"
EXAMPLES = ROOT / "examples"
MODEL = EXAMPLES / "structural-project.json"


def bridge():
    try:
        api.bridge_path()
    except FileNotFoundError:
        pytest.skip("Build integration/valinor/AnvilBridge.csproj for the real project tests.")


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.json")), ids=lambda p: p.stem)
def test_application_examples(path):
    raw = path.read_bytes()
    if path.name in {"isotropic-plastic-curve.json", "ntop-export-inputs.json"}:
        with pytest.raises(ValueError):
            describe(raw)
        return
    summary = describe(raw)
    assert summary["sha256"] == hashlib.sha256(raw).hexdigest()
    assert summary["bytes"] == len(raw)


def test_summary_and_selection_integrity():
    doc = json.loads(MODEL.read_bytes())
    doc["name"] = "PRIVATE_MODEL_NAME"
    summary = describe(json.dumps(doc).encode())
    assert "PRIVATE" not in json.dumps(summary)
    assert (summary["nodes"], summary["elements"], summary["cases"]) == (403, 182, 4)
    doc["mesh"]["nodes"][0][0] += 0.00001
    with pytest.raises(ValueError):
        describe(json.dumps(doc).encode())


@pytest.mark.parametrize("data", [b"", b"[]", b"{", b'{"kind":"shell_panel","kind":"solid3d"}',
                                  b'{"schema_version":NaN}', b'{"data":1e999}', b'{"kind":[]}',
                                  b'{"kind":"../file","schema_version":"1.0"}', b'{"shape":"box","run":true}'])
def test_reject_bad_model(data):
    with pytest.raises(ValueError):
        describe(data)


def test_missing_runtime_never_searches_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "AnvilBridge.exe").write_bytes(b"")
    monkeypatch.setenv("ANVIL_VALINOR_BRIDGE", "AnvilBridge.exe")
    with pytest.raises(ValueError, match="absolute"):
        api.bridge_path()


def test_no_overwrite_even_if_target_is_created_during_staging(tmp_path, monkeypatch):
    target = tmp_path / "new.valinor"

    def competing_writer(job):
        Path(job["Output"]).write_bytes(b"temporary")
        target.write_bytes(b"someone else's project")
        return {"sha256": job["ModelDigest"], "snapshot": hashlib.sha256(b"temporary").hexdigest()}

    monkeypatch.setattr(api, "_call", competing_writer)
    with pytest.raises(FileExistsError):
        api.transfer("create", model=MODEL, output=target)
    assert target.read_bytes() == b"someone else's project"
    assert not list(tmp_path.glob(".anvil-*"))


def test_multi_document_revisions_and_history(tmp_path):
    bridge()
    original = tmp_path / "Study α.valinor"
    first = api.transfer("create", model=MODEL, output=original)
    saved = original.read_bytes()
    second = tmp_path / "two.valinor"
    added = api.transfer("add", project=original, expected=first["snapshot"], model=MODEL, output=second)
    assert original.read_bytes() == saved and added["document"] != first["document"]
    current = api.transfer("list", project=second)
    assert current["snapshot"] == added["snapshot"]
    assert [doc["name"] for doc in current["documents"]] == [MODEL.name, MODEL.name]
    assert all(doc["supported"] for doc in current["documents"])
    revision = tmp_path / "third.valinor"
    changed = tmp_path / "revised.json"
    changed.write_bytes(b"\xef\xbb\xbf" + MODEL.read_bytes() + b"\r\n")
    new = api.transfer("revise", project=second, expected=added["snapshot"], model=changed,
                       output=revision, document=first["document"])
    assert new["sequence"] == 1 and new["document"] == first["document"]
    summary = api.transfer("list", project=revision)
    assert summary["generation"] == 3 and summary["project"] == first["project"]
    assert summary["documents"][1] == current["documents"][1]
    assert len(summary["history"]) == 2
    select = dict(project=revision, document=first["document"], expected=new["snapshot"])
    prior = summary["history"][-1]["id"]
    old = api.transfer("list", project=revision, revision=prior, expected=new["snapshot"])
    assert old["documents"] == current["documents"]
    for version, expected in [(None, changed), (prior, MODEL)]:
        path = tmp_path / f"export-{version}.json"
        api.transfer("extract", **select, revision=version, output=path)
        assert path.read_bytes() == expected.read_bytes()
        assert api.transfer("review", **select, revision=version) == describe(path.read_bytes())
    with pytest.raises(ValueError, match="read-only"):
        api.transfer("revise", **select, model=MODEL, output=tmp_path / "bad.valinor", revision=prior)
    with pytest.raises(ValueError, match="changed"):
        api.transfer("add", project=second, expected=first["snapshot"], model=MODEL,
                     output=tmp_path / "stale.valinor")
    assert not (tmp_path / "stale.valinor").exists()


def test_multichunk_copy_and_sidecars(tmp_path):
    bridge()
    large = tmp_path / "large.json"
    large.write_bytes(MODEL.read_bytes() + b" " * 4194304)
    project = tmp_path / "large.valinor"
    meta = api.transfer("create", model=large, output=project)
    copy = tmp_path / "large-copy.json"
    api.transfer("extract", project=project, output=copy, document=meta["document"], expected=meta["snapshot"])
    assert copy.read_bytes() == large.read_bytes()
    for suffix in ("-wal", "-shm", "-journal"):
        other = tmp_path / f"new{suffix}.valinor"
        Path(str(other) + suffix).write_bytes(b"pending")
        with pytest.raises(ValueError, match="sidecars"):
            api.transfer("create", model=MODEL, output=other)
        assert not other.exists()
    Path(str(project) + "-wal").write_bytes(b"pending")
    with pytest.raises(ValueError, match="Companion"):
        api.transfer("list", project=project)


def test_corrupt_project_refused(tmp_path):
    bridge()
    file = tmp_path / "broken.valinor"
    file.write_bytes(b"not a database")
    with pytest.raises(ValueError, match="VALINOR"):
        api.transfer("list", project=file)


def test_native_session_resave_and_foreign_documents(tmp_path):
    bridge()
    probe = Path(__file__).parent / "valinor/bin/Release/net10.0-windows/ProjectProbe.exe"
    if not probe.is_file():
        pytest.skip("Build tests/valinor/ProjectProbe.csproj for the host session test.")
    initial = tmp_path / "original.valinor"
    mixed = tmp_path / "mixed.valinor"
    first = api.transfer("create", model=MODEL, output=initial)
    ids = json.loads(subprocess.check_output([probe, tmp_path, initial, mixed], timeout=60))
    info = api.transfer("list", project=mixed)
    assert info["documents"][0]["sha256"] == first["sha256"]
    assert info["documents"][1]["bytes"] > 4 * 1024**2
    select = dict(project=mixed, expected=info["snapshot"])
    for key in ("Id", "future", "invalid"):
        dest = tmp_path / "refused.json"
        with pytest.raises(ValueError):
            api.transfer("extract", **select, document=ids[key], output=dest)
        assert not dest.exists()
    result = tmp_path / "new.valinor"
    api.transfer("add", **select, model=EXAMPLES / "modal-solid.json", output=result)
    newer = api.transfer("list", project=result)
    assert newer["documents"][:-1] == info["documents"]
    assert api.transfer("list", **select) == info
