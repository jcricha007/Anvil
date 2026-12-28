"""Boundary tests: a report cannot outvote either independent archive reader."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from anvil import coupling_review as review
from anvil.cfd_transfer import _digest


@pytest.fixture
def replayed(monkeypatch):
    pressure = {"fixture": "pressure", "p": 1}
    case = {"fixture": "unloaded"}
    left = {"pressure": copy.deepcopy(pressure), "transfer": {
        "format": "anvil-one-way-pressure", "source_case_sha256": _digest(case),
        "region": "interface", "source_force_n": [0, 0, 1],
        "target_force_n": [0, 0, 1], "source_moment_nm": [0, 0, 0],
        "target_moment_nm": [0, 0, 0],
    }}
    right = {"pressure": pressure, "region": "interface",
             "unloaded_case": SimpleNamespace(model_dump=lambda **_: case),
             "fluid_iteration": 3, "solid_iteration": 3}
    check = {"passed": True, "force_mismatch_n": 0.0, "displacement_mismatch_m": 0.0}

    def one_way(path):
        assert path == Path("one")
        return left

    def two_way(path):
        assert path == Path("two")
        return {"checks": check}, right

    monkeypatch.setattr(review, "read_one_way_run", one_way)
    monkeypatch.setattr(review, "_read_fsi_evidence", two_way)
    return left, right


def test_matched_replays_keep_distinct_claims(replayed, capsys):
    assert review.main(["one", "two"]) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert not captured.err
    assert report["status"] == "matched_archives_replayed"
    assert report["engineering_qualification"] == "not_assessed"
    assert report["one_way"]["mapped_force_n"] == [0, 0, 1]
    assert report["two_way"]["equilibrium"]["passed"] is True


@pytest.mark.parametrize(("mismatch", "message"), [
    ("pressure", "pressure evidence"),
    ("case", "unloaded structural case"),
    ("region", "interface region"),
    ("mapping", "planar one-way"),
])
def test_mismatched_archives_do_not_produce_success(replayed, capsys, mismatch, message):
    left, right = replayed
    if mismatch == "pressure":
        right["pressure"]["p"] = 2
    elif mismatch == "case":
        left["transfer"]["source_case_sha256"] = "0" * 64
    elif mismatch == "region":
        right["region"] = "other"
    else:
        left["transfer"]["mapping_options"] = {"method": "shared-quadratic"}
    assert review.main(["one", "two"]) == 2
    captured = capsys.readouterr()
    assert not captured.out and message in captured.err


@pytest.mark.parametrize("reader", ["read_one_way_run", "_read_fsi_evidence"])
def test_failed_replay_never_emits_a_review(replayed, monkeypatch, capsys, reader):
    def refuse(_):
        raise ValueError("archive check failed")

    monkeypatch.setattr(review, reader, refuse)
    assert review.main(["one", "two"]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "archive check failed" in captured.err
