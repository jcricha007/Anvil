"""Synthetic orchestration/comparison tests; native evidence has separate gates."""
import csv
import json
import threading
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from anvil import forced_time_studies as study
from anvil.forced_dynamics import ForcedDynamicsRequest
from anvil.io import case_digest
from anvil.nonlinear_study_archives import seal_study


@pytest.fixture
def plan():
    data = study.default_forced_time_study().model_dump()
    data["response"]["load_factors"] = [0.0, 1.0, 0.0]
    return study.ForcedTimeStudy.model_validate(data)


def fake_native(monkeypatch, profile=None, fail_at=None, event=None):
    calls = []
    def solve(request, root, **kwargs):
        request = ForcedDynamicsRequest.model_validate(request.model_dump())
        calls.append(request)
        if fail_at == len(calls):
            raise RuntimeError("synthetic native failure")
        folder = Path(root) / ("forced-dynamics-" + str(len(calls)))
        folder.mkdir(parents=True)
        frames = []
        for i in range(1, len(request.load_factors)):
            time = i * request.dt_s
            value = profile(time, request) if profile else time * 1e-5
            frames.append(dict(step=i, time_s=time,
                               displacement_m=[[value, 0., 0.]],
                               ip_stress_pa=[[[value * 1e9, 0., 0., 0., 0., 0.]]],
                               ip_von_mises_pa=[[abs(value * 1e9)]]))
        payload = dict(request=request.model_dump(mode="json"),
                       result=dict(frames=frames), report=dict(executable_sha256="a" * 64))
        (folder / "synthetic.json").write_text(json.dumps(payload), encoding="utf-8")
        if event is not None:
            event.set()
        return folder
    def read(folder):
        payload = json.loads((Path(folder) / "synthetic.json").read_text())
        payload["request"] = ForcedDynamicsRequest.model_validate(payload["request"])
        return payload
    monkeypatch.setattr(study, "solve_forced_dynamics", solve)
    monkeypatch.setattr(study, "read_forced_run", read)
    return calls


def reseal(root):
    report = json.loads((root / "run.json").read_text())
    seal_study(root, report)


def test_default_has_60_120_240_samples_and_identical_loading():
    p = study.default_forced_time_study()
    requests = [study.time_study_request(p, f) for f in [1, 2, 4]]
    assert [len(r.load_factors) - 1 for r in requests] == [60, 120, 240]
    original = study.default_forced_request()
    assert requests[1].dt_s == original.dt_s
    np.testing.assert_allclose(requests[1].load_factors, original.load_factors, rtol=0, atol=1e-14)
    for r in requests:
        assert r.times[-1] == pytest.approx(original.times[-1])
        assert r.case == original.case and r.modes == original.modes


def test_interpolation_preserves_knots_and_input(plan):
    before = plan.model_dump()
    fine = study.time_study_request(plan, 4)
    assert fine.load_factors == [0, .25, .5, .75, 1, .75, .5, .25, 0]
    assert fine.load_factors[::4] == plan.response.load_factors
    assert fine.dt_s * 4 == plan.response.dt_s
    assert plan.model_dump() == before
    for bad in (True, 3, 0):
        with pytest.raises(ValueError):
            study.time_study_request(plan, bad)


@pytest.mark.parametrize("field,value", [
    ("refinement_factors", [1, 2, 3]), ("refinement_factors", [True, 2, 4]),
    ("refinement_factors", [1, 4, 2]), ("refinement_factors", [1, 2]),
    ("displacement_absolute_limit_m", 0), ("stress_absolute_limit_pa", float("nan")),
    ("displacement_relative_limit", float("inf")), ("stress_relative_limit", -.1),
])
def test_invalid_plan(plan, field, value):
    data = plan.model_dump(); data[field] = value
    with pytest.raises(ValueError):
        study.ForcedTimeStudy.model_validate(data)


def test_refinement_budgets_checked_before_execution(plan, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(study, "solve_forced_dynamics", lambda *a, **k: called.append(1))
    data = plan.model_dump()
    data["response"]["load_factors"] = [0] * 77
    with pytest.raises(ValueError):
        study.run_forced_time_study(data, tmp_path)
    assert not called and not list(tmp_path.iterdir())
    data = plan.model_dump(); data["response"]["dt_s"] = 1e-9
    with pytest.raises(ValueError):
        study.ForcedTimeStudy.model_validate(data)


def test_complete_study_replay_and_csv(plan, tmp_path, monkeypatch):
    calls = fake_native(monkeypatch)
    root = study.run_forced_time_study(plan, tmp_path)
    loaded = study.read_forced_time_study(root)
    assert len(calls) == 3 and loaded["result"]["criteria_met"]
    assert [r["samples"] for r in loaded["result"]["rows"]] == [2, 4, 8]
    assert [r["refinement"] for r in loaded["result"]["rows"]] == [1, 2, 4]
    assert loaded["result"]["changes"][-1]["coincident_displacement"]["error"] == 0
    path = study.export_forced_time_csv(root, tmp_path / "study.csv", expected_report=loaded["report"])
    rows = list(csv.DictReader(path.open()))
    assert len(rows) == 3
    assert rows[-1]["study_request_sha256"] == case_digest(plan)
    assert rows[-1]["executable_sha256"] == "a" * 64
    for output in (path, root / "unsafe.csv", tmp_path / "bad.txt"):
        with pytest.raises(ValueError):
            study.export_forced_time_csv(root, output)


def test_peak_aliasing_detected_even_when_coincident_fields_agree(plan, tmp_path, monkeypatch):
    # A true common signal has zeros at all coarse/medium samples, but the
    # finest series exposes peaks. Aligned-only comparison would falsely pass.
    dt = plan.response.dt_s
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 * np.sin(2 * np.pi * t / dt))
    root = study.run_forced_time_study(plan, tmp_path)
    loaded = study.read_forced_time_study(root)
    c = loaded["result"]["changes"][-1]
    assert c["coincident_displacement"]["passed"] and c["coincident_stress"]["passed"]
    assert not c["peak_displacement"]["passed"] and not c["peak_von_mises"]["passed"]
    assert loaded["report"]["status"] == "criteria_not_met"
    study.export_forced_time_csv(root, tmp_path / "unmet.csv")


def test_zero_response_and_absolute_floor(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: 0.0)
    data = plan.model_dump(); data["response"]["load_factors"] = [0., 0., 0.]
    root = study.run_forced_time_study(data, tmp_path)
    c = study.read_forced_time_study(root)["result"]["changes"][-1]
    for key in ("coincident_displacement", "coincident_stress", "peak_displacement", "peak_von_mises"):
        assert c[key]["passed"] and c[key]["relative"] == 0
    assert c["coincident_displacement"]["allowed"] == plan.displacement_absolute_limit_m
    assert c["coincident_stress"]["allowed"] == plan.stress_absolute_limit_pa


@pytest.mark.parametrize("mutation", ["request", "identity", "frames", "time", "step", "result", "status", "digest", "duplicate", "extra", "checksum", "path"])
def test_replay_rejects_tampering(plan, tmp_path, monkeypatch, mutation):
    fake_native(monkeypatch)
    root = study.run_forced_time_study(plan, tmp_path)
    report = json.loads((root / "run.json").read_text())
    payload_path = root / report["records"][-1] / "synthetic.json"
    payload = json.loads(payload_path.read_text())
    if mutation == "request": payload["request"]["damping_ratio"] += .01
    if mutation == "identity": payload["report"]["executable_sha256"] = "b" * 64
    if mutation == "frames": payload["result"]["frames"].pop()
    if mutation == "time": payload["result"]["frames"][0]["time_s"] *= 2
    if mutation == "step": payload["result"]["frames"][0]["step"] = 5
    if mutation in ("request", "identity", "frames", "time", "step"):
        payload_path.write_text(json.dumps(payload)); reseal(root)
    if mutation == "result": report["results"]["rows"][-1]["peak_sample_displacement_m"] += 1
    if mutation == "status": report["status"] = "criteria_not_met"
    if mutation == "digest": report["request_sha256"] = "b" * 64
    if mutation == "duplicate": report["records"][1] = report["records"][0]
    if mutation == "path": report["records"][1] = "../escape"
    if mutation in ("result", "status", "digest", "duplicate", "path"):
        (root / "run.json").write_text(json.dumps(report))
    if mutation == "extra":
        (root / "solves" / "extra").mkdir(); reseal(root)
    if mutation == "checksum": payload_path.write_text(payload_path.read_text() + " ")
    with pytest.raises(ValueError):
        study.read_forced_time_study(root)


def test_snapshot_export_rejects_changed_report(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch)
    root = study.run_forced_time_study(plan, tmp_path)
    loaded = study.read_forced_time_study(root)
    previous = deepcopy(loaded["report"])
    changed = deepcopy(previous); changed["note"] = "changed"
    (root / "run.json").write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="changed since review"):
        study.export_forced_time_csv(root, tmp_path / "stale.csv", expected_report=previous)
    assert not (tmp_path / "stale.csv").exists()


@pytest.mark.parametrize("mode", ["before", "after_one", "native_failure"])
def test_partial_cancelled_failed_are_not_reviewable(plan, tmp_path, monkeypatch, mode):
    event = threading.Event()
    if mode == "before": event.set()
    calls = fake_native(monkeypatch, fail_at=2 if mode == "native_failure" else None,
                        event=event if mode == "after_one" else None)
    with pytest.raises(study.NativeCheckError):
        study.run_forced_time_study(plan, tmp_path, cancel_event=event)
    root = next(tmp_path.iterdir())
    report = json.loads((root / "run.json").read_text())
    assert report["passed"] is False
    assert report["status"] == ("failed" if mode == "native_failure" else "cancelled")
    assert len(calls) == {"before": 0, "after_one": 1, "native_failure": 2}[mode]
    with pytest.raises(ValueError):
        study.read_forced_time_study(root)


def test_same_peaks_do_not_hide_coincident_field_change(plan, tmp_path, monkeypatch):
    # Equal absolute peaks, opposite displacement/stress sign at all samples.
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 if len(r.load_factors) < 9 else -1e-5)
    root = study.run_forced_time_study(plan, tmp_path)
    result = study.read_forced_time_study(root)["result"]
    change = result["changes"][-1]
    assert change["peak_displacement"]["passed"] and change["peak_von_mises"]["passed"]
    assert not change["coincident_displacement"]["passed"]
    assert not change["coincident_stress"]["passed"]
    assert not result["criteria_met"]


def test_criteria_apply_to_final_pair_and_preserve_coarse_diagnostic(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 if len(r.load_factors) == 3 else 2e-5)
    root = study.run_forced_time_study(plan, tmp_path)
    result = study.read_forced_time_study(root)["result"]
    assert not result["changes"][0]["criteria_met"]
    assert result["changes"][1]["criteria_met"] and result["criteria_met"]
    assert result["criterion_pair"] == [2, 4]


def test_refinement_rejects_float_not_just_nonmember(plan):
    with pytest.raises(ValueError):
        study.time_study_request(plan, 2.0)


@pytest.mark.parametrize("passed", [True, False])
def test_markdown_report_checked_identity_and_determinism(plan, tmp_path, monkeypatch, passed):
    from anvil.forced_time_reports import export_forced_time_report
    fake_native(monkeypatch, profile=None if passed else lambda t, r: 1e-5 if len(r.load_factors) < 9 else -1e-5)
    root = study.run_forced_time_study(plan, tmp_path)
    loaded = study.read_forced_time_study(root)
    path = export_forced_time_report(root, tmp_path / "evidence.md", expected_report=loaded["report"])
    other = export_forced_time_report(root, tmp_path / "copy.md")
    assert path.read_bytes() == other.read_bytes()
    text = path.read_text(encoding="utf-8")
    assert case_digest(plan) in text and "a" * 64 in text
    for row in loaded["result"]["rows"]:
        assert row["request_sha256"] in text and row["run_directory"] in text
        assert f"### {row['refinement']}x refinement" in text
        assert format(row["dt_s"], ".17g") in text
    assert f"Final 2x-to-4x pair: {'PASS' if passed else 'FAIL'}" in text
    assert "No mesh/modal convergence, physical validation or bound on between-sample peaks" in text
    assert "absolute tolerance + relative tolerance * scale" in text
    for output in (path, root / "unsafe.md", tmp_path / "bad.txt"):
        with pytest.raises(ValueError):
            export_forced_time_report(root, output)


@pytest.mark.parametrize("mutation", ["stale", "checksum", "results", "identity"])
def test_markdown_rejects_changed_evidence_before_writing(plan, tmp_path, monkeypatch, mutation):
    from anvil.forced_time_reports import export_forced_time_report
    fake_native(monkeypatch)
    root = study.run_forced_time_study(plan, tmp_path)
    report = study.read_forced_time_study(root)["report"]
    changed = deepcopy(report)
    if mutation == "stale":
        changed["note"] = "changed"
        (root / "run.json").write_text(json.dumps(changed))
    elif mutation == "results":
        changed["results"]["rows"][-1]["samples"] += 1
        (root / "run.json").write_text(json.dumps(changed))
    else:
        payload_path = root / report["records"][-1] / "synthetic.json"
        if mutation == "checksum":
            payload_path.write_text(payload_path.read_text() + " ")
        else:
            payload = json.loads(payload_path.read_text())
            payload["report"]["executable_sha256"] = "b" * 64
            payload_path.write_text(json.dumps(payload))
            reseal(root)
    output = tmp_path / "new-directory" / "report.md"
    with pytest.raises(ValueError):
        export_forced_time_report(root, output, expected_report=report if mutation == "stale" else None)
    assert not output.parent.exists()
