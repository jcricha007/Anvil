"""Synthetic orchestration/comparison tests; native evidence has separate gates."""
import csv
import json
import threading
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from anvil import forced_joint_studies as study
from anvil.forced_dynamics import ForcedDynamicsRequest
from anvil.io import case_digest
from anvil.nonlinear_study_archives import seal_study


@pytest.fixture
def plan():
    data = study.default_forced_joint_study().model_dump()
    data["response"]["load_factors"] = [0.0, 1.0, 0.0]
    return study.ForcedJointStudy.model_validate(data)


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
    p = study.default_forced_joint_study()
    requests = [study.joint_study_request(p, p.mode_counts[0], f) for f in [1, 2, 4]]
    assert [len(r.load_factors) - 1 for r in requests] == [60, 120, 240]
    from anvil.forced_dynamics import default_forced_request
    original = default_forced_request()
    assert requests[1].dt_s == original.dt_s
    np.testing.assert_allclose(requests[1].load_factors, original.load_factors, rtol=0, atol=1e-14)
    for r in requests:
        assert r.times[-1] == pytest.approx(original.times[-1])
        assert r.case == original.case and r.modes == original.modes


def test_interpolation_preserves_knots_and_input(plan):
    before = plan.model_dump()
    fine = study.joint_study_request(plan, plan.mode_counts[0], 4)
    assert fine.load_factors == [0, .25, .5, .75, 1, .75, .5, .25, 0]
    assert fine.load_factors[::4] == plan.response.load_factors
    assert fine.dt_s * 4 == plan.response.dt_s
    assert plan.model_dump() == before
    for bad in (True, 3, 0):
        with pytest.raises(ValueError):
            study.joint_study_request(plan, plan.mode_counts[0], bad)


@pytest.mark.parametrize("field,value", [
    ("refinement_factors", [1, 2, 3]), ("refinement_factors", [True, 2, 4]),
    ("refinement_factors", [1, 4, 2]), ("refinement_factors", [1, 2]),
    ("displacement_absolute_limit_m", 0), ("stress_absolute_limit_pa", float("nan")),
    ("displacement_relative_limit", float("inf")), ("stress_relative_limit", -.1),
])
def test_invalid_plan(plan, field, value):
    data = plan.model_dump(); data[field] = value
    with pytest.raises(ValueError):
        study.ForcedJointStudy.model_validate(data)


def test_refinement_budgets_checked_before_execution(plan, tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(study, "solve_forced_dynamics", lambda *a, **k: called.append(1))
    data = plan.model_dump()
    data["response"]["load_factors"] = [0] * 77
    with pytest.raises(ValueError):
        study.run_forced_joint_study(data, tmp_path)
    assert not called and not list(tmp_path.iterdir())
    data = plan.model_dump(); data["response"]["dt_s"] = 1e-9
    with pytest.raises(ValueError):
        study.ForcedJointStudy.model_validate(data)


def test_complete_study_replay_and_csv(plan, tmp_path, monkeypatch):
    calls = fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path)
    loaded = study.read_forced_joint_study(root)
    assert len(calls) == 9 and loaded["result"]["criteria_met"]
    assert [r["samples"] for r in loaded["result"]["rows"]] == [2, 4, 8] * 3
    assert [r["refinement"] for r in loaded["result"]["rows"]] == [1, 2, 4] * 3
    assert loaded["result"]["changes"][-1]["coincident_displacement"]["error"] == 0
    path = study.export_forced_joint_csv(root, tmp_path / "study.csv", expected_report=loaded["report"])
    rows = list(csv.DictReader(path.open()))
    assert len(rows) == 9
    assert rows[-1]["study_request_sha256"] == case_digest(plan)
    assert rows[-1]["executable_sha256"] == "a" * 64
    for output in (path, root / "unsafe.csv", tmp_path / "bad.txt"):
        with pytest.raises(ValueError):
            study.export_forced_joint_csv(root, output)


def test_peak_aliasing_detected_even_when_coincident_fields_agree(plan, tmp_path, monkeypatch):
    # A true common signal has zeros at all coarse/medium samples, but the
    # finest series exposes peaks. Aligned-only comparison would falsely pass.
    dt = plan.response.dt_s
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 * np.sin(2 * np.pi * t / dt))
    root = study.run_forced_joint_study(plan, tmp_path)
    loaded = study.read_forced_joint_study(root)
    c = loaded["result"]["changes"][-1]
    assert c["coincident_displacement"]["passed"] and c["coincident_stress"]["passed"]
    assert not c["peak_displacement"]["passed"] and not c["peak_von_mises"]["passed"]
    assert loaded["report"]["status"] == "criteria_not_met"
    study.export_forced_joint_csv(root, tmp_path / "unmet.csv")


def test_zero_response_and_absolute_floor(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: 0.0)
    data = plan.model_dump(); data["response"]["load_factors"] = [0., 0., 0.]
    root = study.run_forced_joint_study(data, tmp_path)
    c = study.read_forced_joint_study(root)["result"]["changes"][-1]
    for key in ("coincident_displacement", "coincident_stress", "peak_displacement", "peak_von_mises"):
        assert c[key]["passed"] and c[key]["relative"] == 0
    assert c["coincident_displacement"]["allowed"] == plan.displacement_absolute_limit_m
    assert c["coincident_stress"]["allowed"] == plan.stress_absolute_limit_pa


@pytest.mark.parametrize("mutation", ["request", "identity", "frames", "time", "step", "result", "status", "digest", "duplicate", "extra", "checksum", "path"])
def test_replay_rejects_tampering(plan, tmp_path, monkeypatch, mutation):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path)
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
        study.read_forced_joint_study(root)


def test_snapshot_export_rejects_changed_report(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path)
    loaded = study.read_forced_joint_study(root)
    previous = deepcopy(loaded["report"])
    changed = deepcopy(previous); changed["note"] = "changed"
    (root / "run.json").write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="changed since review"):
        study.export_forced_joint_csv(root, tmp_path / "stale.csv", expected_report=previous)
    assert not (tmp_path / "stale.csv").exists()


@pytest.mark.parametrize("mode", ["before", "after_one", "native_failure"])
def test_partial_cancelled_failed_are_not_reviewable(plan, tmp_path, monkeypatch, mode):
    event = threading.Event()
    if mode == "before": event.set()
    calls = fake_native(monkeypatch, fail_at=2 if mode == "native_failure" else None,
                        event=event if mode == "after_one" else None)
    with pytest.raises(study.NativeCheckError):
        study.run_forced_joint_study(plan, tmp_path, cancel_event=event)
    root = next(tmp_path.iterdir())
    report = json.loads((root / "run.json").read_text())
    assert report["passed"] is False
    assert report["status"] == ("failed" if mode == "native_failure" else "cancelled")
    assert len(calls) == {"before": 0, "after_one": 1, "native_failure": 2}[mode]
    with pytest.raises(ValueError):
        study.read_forced_joint_study(root)


def test_same_peaks_do_not_hide_coincident_field_change(plan, tmp_path, monkeypatch):
    # Equal absolute peaks, opposite displacement/stress sign at all samples.
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 if len(r.load_factors) < 9 else -1e-5)
    root = study.run_forced_joint_study(plan, tmp_path)
    result = study.read_forced_joint_study(root)["result"]
    change = result["changes"][-1]
    assert change["peak_displacement"]["passed"] and change["peak_von_mises"]["passed"]
    assert not change["coincident_displacement"]["passed"]
    assert not change["coincident_stress"]["passed"]
    assert not result["criteria_met"]


def test_criteria_apply_to_final_pair_and_preserve_coarse_diagnostic(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: 1e-5 if len(r.load_factors) == 3 else 2e-5)
    root = study.run_forced_joint_study(plan, tmp_path)
    result = study.read_forced_joint_study(root)["result"]
    assert not result["changes"][0]["criteria_met"]
    assert all(c["criteria_met"] for c in result["changes"] if c["required"]) and result["criteria_met"]
    assert result["criterion_corner"] == dict(mode_counts=[12, 20], refinement_factors=[2, 4])


def test_refinement_rejects_float_not_just_nonmember(plan):
    with pytest.raises(ValueError):
        study.joint_study_request(plan, plan.mode_counts[0], 2.0)


@pytest.mark.parametrize("counts", [[6, 6, 20], [6, 20, 12], [6, 12, 21], [True, 12, 20], [6., 12, 20], [5, 12, 20]])
def test_mode_budget_and_strictness(plan, counts, monkeypatch, tmp_path):
    calls = fake_native(monkeypatch)
    data = plan.model_dump(); data["mode_counts"] = counts
    with pytest.raises(ValueError):
        study.run_forced_joint_study(data, tmp_path)
    assert not calls and not list(tmp_path.iterdir())


def test_all_nine_requests_preserve_physical_force(plan):
    from anvil.solids import applied_forces
    original = plan.model_dump()
    for m in plan.mode_counts:
        for r in plan.refinement_factors:
            request = study.joint_study_request(plan, m, r)
            assert request.case == plan.response.case
            np.testing.assert_array_equal(applied_forces(request.case), applied_forces(plan.response.case))
            np.testing.assert_allclose(np.interp(request.times, plan.response.times, plan.response.load_factors), request.load_factors, atol=1e-14, rtol=0)
            assert request.density_kg_m3 == plan.response.density_kg_m3
            assert request.damping_ratio == plan.response.damping_ratio
            assert request.times[-1] == pytest.approx(plan.response.times[-1])
    assert plan.model_dump() == original


@pytest.mark.parametrize("mode,refinement", [(12, 2), (12, 4), (20, 2), (20, 4)])
def test_each_final_corner_cell_is_required(plan, mode, refinement, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: -1e-5 if r.modes == mode and len(r.load_factors)-1 == 2*refinement else 1e-5)
    root = study.run_forced_joint_study(plan, tmp_path)
    result = study.read_forced_joint_study(root)["result"]
    assert len(result["changes"]) == 12
    required = [c for c in result["changes"] if c["required"]]
    assert len(required) == 4
    assert sum(not c["criteria_met"] for c in required) == 2
    assert not result["criteria_met"]


def test_mixed_modes_cannot_hide_behind_time_agreement(plan, tmp_path, monkeypatch):
    fake_native(monkeypatch, profile=lambda t, r: r.modes * 1e-5)
    result = study.read_forced_joint_study(study.run_forced_joint_study(plan, tmp_path))["result"]
    assert all(c["criteria_met"] for c in result["changes"] if c["axis"] == "time")
    assert not result["criteria_met"]


@pytest.mark.parametrize("mutation", ["shape", "nonfinite", "empty"])
def test_field_mismatch_rejected(plan, tmp_path, monkeypatch, mutation):
    fake_native(monkeypatch)
    root = study.run_forced_joint_study(plan, tmp_path)
    report = json.loads((root / "run.json").read_text())
    path = root / report["records"][0] / "synthetic.json"
    payload = json.loads(path.read_text())
    payload["result"]["frames"][0]["displacement_m"] = {"shape": [[0, 0]], "nonfinite": [[float("nan"), 0, 0]], "empty": []}[mutation]
    path.write_text(json.dumps(payload)); reseal(root)
    with pytest.raises(ValueError):
        study.read_forced_joint_study(root)
