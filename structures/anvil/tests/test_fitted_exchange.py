"""Manufactured responses on genuinely displaced, independently captured wall meshes."""
import json
from pathlib import Path
import sys

import numpy as np
import pytest

pytest.importorskip("whisper.pressure_exchange")
from anvil.fitted_case import digest
from anvil.fitted_exchange import exchange, main, WallMotion
from anvil.fitted_feedback import interface
from anvil.whisper_guard import export_pressure
from test_fitted_pair import exterior, installation, TET
from test_whisper_guard import installation as foam, manufactured, WALL


def setup(root, monkeypatch, route, order="C3D4"):
    if route == "su2":
        part = root/"reference"
        view = installation(part, exterior(part, monkeypatch), "interface", monkeypatch, order)
    else:
        view = foam(root, monkeypatch, order)
    marker = view["preview"]["data"]["setup"]["flight"]["markers"][0]
    plan = dict(directory=str(view["root"]), preview_sha256=view["preview"]["sha256"], length_mm=10.,
                settings=dict(region=marker, relaxation=1., max_iterations=5, displacement_absolute_m=1.e-14,
                              force_absolute_n=1.e-12), replies=[])
    return view, plan


def answer(folder, monkeypatch, request, *, multiplier=1., points=None):
    marker = request["marker"]
    xyz = np.asarray(request["positions_m"]) if points is None else points
    if marker == "interface":
        source = exterior(folder, monkeypatch, points=xyz, multiplier=multiplier)
    else:
        wall = WALL.replace("0 0 0 .01 0 0 0 .01 0 0 0 .01", " ".join(map(str, xyz.ravel())))
        source = manufactured(folder, multiplier=multiplier, wall=wall)
    out = folder/"bundle"
    packet = export_pressure(source, out, marker=marker, reference_pressure_pa=101325.)
    return dict(directory=str(out), request_sha256=digest(request), packet_sha256=digest(packet))


@pytest.mark.parametrize("route", ["su2", "foam"])
@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_return_and_replay(tmp_path, monkeypatch, route, order):
    view, plan = setup(tmp_path, monkeypatch, route, order)
    pending = exchange(plan, tmp_path)
    assert pending["status"] == "awaiting_pressure"
    req = pending["request"]
    assert req["iteration"] == 2 and np.max(abs(TET-req["positions_m"])) > 1.e-12
    plan["replies"].append(answer(tmp_path/"reply", monkeypatch, req))
    complete = exchange(plan, tmp_path)
    assert complete["sha256"] == digest(complete["data"])
    assert complete["data"]["equilibrium"]["max_change_mm"] < 1.e-10
    assert not complete["data"]["flight_qualified"]
    plan["replies"][0]["request_sha256"] = "e"*64
    with pytest.raises(ValueError, match="different motion"):
        exchange(plan, tmp_path)


def test_sequential_response_and_stale_geometry(tmp_path, monkeypatch):
    view, plan = setup(tmp_path, monkeypatch, "su2")
    first = exchange(plan, tmp_path)["request"]
    plan["replies"] = [answer(tmp_path/"wrong", monkeypatch, first, points=TET)]
    with pytest.raises(ValueError, match="deformation"):
        exchange(plan, tmp_path)
    replies = []
    def participant(request, key):
        reply = answer(tmp_path/str(request["iteration"]), monkeypatch, request, multiplier=1.01)
        assert reply["request_sha256"] == key
        replies.append(reply)
        return Path(reply["directory"])
    plan["replies"] = []
    result = exchange(plan, tmp_path, participant=participant)
    assert result["data"]["equilibrium"]["max_change_mm"] > 0.
    assert len(replies) == 2
    plan["replies"] = replies
    assert exchange(plan, tmp_path) == result
    replies[-1]["packet_sha256"] = "a"*64
    with pytest.raises(ValueError, match="reviewed pin"):
        exchange(plan, tmp_path)


def test_vertex_work_for_arbitrary_pressure(tmp_path, monkeypatch):
    view, _ = setup(tmp_path, monkeypatch, "foam", "C3D10")
    wall = interface(view, include_wall=True)
    P = wall["P"]
    rng = np.random.default_rng(42)
    sites = rng.normal(size=wall["points"].shape)*1.e-7
    motion, errors = WallMotion(wall)(sites)
    pressure = rng.normal(size=4)*1000
    forces = -(wall["area"]*(P@pressure))[:, None]*wall["normals"]
    assert np.sum(forces*sites) == pytest.approx(np.sum((P.T@forces)*motion), abs=1.e-16)
    assert errors["normal_work_defect_m"] < 1.e-13


def test_external_append_cli(tmp_path, monkeypatch):
    view, plan = setup(tmp_path, monkeypatch, "foam")
    plan["directory"] = str(Path(view["root"]).relative_to(tmp_path))
    original = tmp_path/"plan.json"
    original.write_text(json.dumps(plan))
    pending = tmp_path/"request.json"
    sub = tmp_path/"reports"
    sub.mkdir()
    revised, report = sub/"revised.json", sub/"report.json"

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["exchange", *map(str, args)])
        main()

    command(original, pending)
    request = json.loads(pending.read_text())
    reply = answer(tmp_path/"response", monkeypatch, request["request"])
    bundle = Path(reply["directory"])
    command(original, revised, "--append", pending, bundle)
    assert json.loads(original.read_text()) == plan
    assert json.loads(revised.read_text())["replies"] == [reply]
    command(revised, report)
    assert json.loads(report.read_text())["data"]["status"] == "equilibrium_checks_passed"
    with pytest.raises(ValueError, match="outside"):
        command(original, bundle/"plan.json", "--append", pending, bundle)
    request["request"]["positions_m"][0][0] += .01
    pending.write_text(json.dumps(request))
    invalid = tmp_path/"invalid.json"
    with pytest.raises(ValueError, match="current pending"):
        command(original, invalid, "--append", pending, bundle)
    assert not invalid.exists()
