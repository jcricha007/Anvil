"""Check the real hosted wire contract, then exercise the desktop on Windows."""

import json
from pathlib import Path
import re
import struct
import subprocess
from uuid import UUID, uuid4

import pytest

from anvil import __version__, valinor
from anvil.valinor_models import _MODELS, describe


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "structures/anvil/examples"
MODEL = EXAMPLES / "structural-project.json"
PROBE = ROOT / "tests/valinor-view/bin/Release/net10.0-windows/ReviewProbe.exe"


@pytest.fixture(scope="module")
def bridge():
    try:
        return valinor.bridge_path()
    except FileNotFoundError:
        pytest.skip("Build the optional AnvilBridge with VALINOR v1 contracts.")


def frame(packet):
    raw = json.dumps(packet).encode()
    return struct.pack("<i", len(raw)) + raw


def exchange(bridge, request, rejected=False):
    wire = b"".join(frame(p) if isinstance(p, dict) else p for p in request)
    worker = subprocess.run([str(bridge), "--hosted"], cwd=bridge.parent, input=wire,
                            capture_output=True, timeout=12)
    assert (worker.returncode != 0) == rejected, worker.stderr
    replies = []
    wire = worker.stdout
    while wire:
        length, = struct.unpack("<i", wire[:4])
        assert 0 < length <= 4 * 1024**2 and len(wire) >= 4 + length
        replies.append(json.loads(wire[4:4 + length]))
        wire = wire[4 + length:]
    return replies


@pytest.fixture
def messages():
    summary = json.dumps(describe(MODEL.read_bytes()), indent=2)
    hello = dict(Kind="Hello", Request=1, Document=str(UUID(int=0)), Sequence=0,
                 Protocol=1, App="anvil.fea", Release=__version__, Value=None)
    value = dict(Text=summary, Start=1, End=10, Scroll=0.0)
    opened = dict(hello, Kind="OpenDocument", Request=2, Document=str(uuid4()), Value=value)
    checkpoint = dict(opened, Kind="Checkpoint", Request=3, Value=dict(value, End=20, Scroll=8))
    return hello, opened, checkpoint


def test_registry_tracks_validated_models():
    source = (ROOT / "integration/valinor/Review.cs").read_text(encoding="utf-8")
    registry = source.split("HashSet<string> Kinds", 1)[1].split("};", 1)[0]
    assert set(re.findall(r'"(\w+)"', registry)) == set(_MODELS) | {"shell_draft", "airframe_shell_draft"}


@pytest.mark.parametrize("name", ["tension-mesh-project.json", "tension-project-study.json"])
def test_setup_counts(name):
    summary = describe((EXAMPLES / name).read_bytes())
    assert (summary["nodes"], summary["elements"], summary["supports"], summary["loads"]) == (6, 4, 2, 1)


def test_open_freeze_and_undo_preserve_review(bridge, messages):
    hello, opened, checkpoint = messages
    undo = dict(checkpoint, Kind="Undo", Request=4, Value=None)
    replies = exchange(bridge, [hello, opened, checkpoint, undo])
    assert len(replies) == 4
    for i, (request, reply) in enumerate(zip([hello, opened, checkpoint, undo], replies)):
        assert reply["Kind"] == ("Ready" if i == 0 else "State")
        for field in ("Document", "Protocol", "App", "Release", "Sequence", "Request"):
            assert reply[field] == request[field]
        assert reply["Value"] == (checkpoint["Value"] if i == 3 else request["Value"])


@pytest.mark.parametrize("error", [
    {"App": "other"}, {"Protocol": 2}, {"Release": "0.0.0"}, {"Document": str(uuid4())},
    {"Sequence": 1}, {"Request": 0}, {"Kind": "OpenDocument"}, {"Value": {}},
])
def test_bad_handshake(bridge, messages, error):
    assert exchange(bridge, [{**messages[0], **error}], rejected=True) == []


@pytest.mark.parametrize("change", [
    {"schema": "anvil-model/1"}, {"kind": "unknown_type"}, {"kind": "../model"},
    {"nodes": -1}, {"supports": None}, {"cases": 1.5}, {"bytes": 128 * 1024**2 + 1},
    {"sha256": "a"}, {"file": "external.json"}, {"loads": "two"},
])
def test_bad_summary(bridge, messages, change):
    hello, opened, _ = messages
    draft = opened["Value"]
    draft["Text"] = json.dumps({**json.loads(draft["Text"]), **change})
    assert len(exchange(bridge, [hello, opened], rejected=True)) == 1


@pytest.mark.parametrize("change", [
    lambda c: dict(c, Document=str(uuid4())),
    lambda c: dict(c, Sequence=1),
    lambda c: dict(c, Request=2),
    lambda c: dict(c, Kind="OpenDocument"),
    lambda c: dict(c, Kind="ReadAttachment"),
    lambda c: dict(c, Value=dict(c["Value"], Text=c["Value"]["Text"] + " ")),
    lambda c: dict(c, Value=dict(c["Value"], Start=40000)),
    lambda c: dict(c, Value=dict(c["Value"], Scroll=-1)),
])
def test_read_only_checkpoint(bridge, messages, change):
    hello, opened, checkpoint = messages
    assert len(exchange(bridge, [hello, opened, change(checkpoint)], rejected=True)) == 2


@pytest.mark.parametrize("bad", [b"\0", struct.pack("<i", 4 * 1024**2 + 1), b"\x04\0\0\0{}"])
def test_short_or_oversized_frames(bridge, bad):
    assert exchange(bridge, [bad], rejected=True) == []


def test_real_project_to_host_view(bridge, tmp_path):
    if not PROBE.is_file():
        pytest.skip("Build tests/valinor-view/ReviewProbe.csproj and install WebView2.")
    project = tmp_path / "Frame.valinor"
    written = valinor.transfer("create", model=MODEL, output=project)
    summary = valinor.transfer("review", project=project, expected=written["snapshot"],
                               document=written["document"])
    assert summary == written["model"]
    text = json.dumps(summary, indent=2).replace("\n", "\r\n")
    probe = subprocess.run([str(PROBE), str(bridge)], input=text.encode(), capture_output=True, timeout=90)
    assert probe.returncode == 0, probe.stderr.decode("utf-8", "replace")
    assert b"ANVIL hosted review passed" in probe.stdout
