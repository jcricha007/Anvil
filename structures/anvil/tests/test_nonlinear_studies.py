"""Study contracts, physical monitor oracle and fail-closed orchestration."""

import json
from pathlib import Path
import queue
import threading
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.models import CaseError
from anvil.mystran_native import NativeCheckError
from anvil.nonlinear_studies import NonlinearStudyRequest, compare_series, run_nonlinear_study
from anvil.solid_studies import end_displacement
from anvil.solids import SolidGeometry, SolidMesh, solid_preset


def request(**changes):
    return NonlinearStudyRequest(geometry=SolidGeometry(length_m=.06, width_m=.03, height_m=.02, mesh_size_m=.025), **changes)


@pytest.mark.parametrize("changes", [
    dict(mesh_levels=2), dict(mesh_levels=True), dict(mesh_levels=6), dict(mesh_ratio=1.0),
    dict(mesh_ratio=float("inf")), dict(force_n=0), dict(force_n=-1),
    dict(increment_caps=[.5, .5, .1]), dict(increment_caps=[.1, .2, .3]),
    dict(increment_caps=[.5, .25]), dict(increment_caps=[.5, .25, 0]),
    dict(increment_caps=[.5, .25, float("nan")]), dict(minimum_increment=.2),
    dict(maximum_increments=2), dict(tolerance_relative=0), dict(tolerance_absolute_m=-1),
    dict(plastic_curve=[dict(true_yield_stress_pa=1, equivalent_plastic_strain=0)]),
])
def test_invalid_study_request(changes):
    with pytest.raises(ValidationError):
        request(**changes)


def test_geometry_scope_and_resolution_bounds():
    with pytest.raises(ValidationError, match="box or cylinder"):
        NonlinearStudyRequest(geometry=SolidGeometry(shape="step"))
    with pytest.raises(ValidationError):
        NonlinearStudyRequest(geometry=SolidGeometry(mesh_size_m=1e-6))
    assert request(mode="cantilever", force_n=-50).force_n == -50
    r = request()
    sizes = [r.geometry_at(i).mesh_size_m for i in range(r.mesh_levels)]
    np.testing.assert_allclose(sizes, [.025, .025/1.5, .025/2.25])


def samples(values, *, elements=(10, 20, 40), caps=(.5, .25, .125)):
    return [dict(end_displacement_m=value, elements=n, maximum_accepted_increment=cap)
            for value, n, cap in zip(values, elements, caps)]


@pytest.mark.parametrize("kind", ["mesh", "increment"])
def test_two_changes_required_and_negative_zero_monitors(kind):
    r = request(tolerance_relative=.01, tolerance_absolute_m=1e-8)
    assert compare_series(r, samples([-1., -1.005, -1.009]), kind)["criteria_met"]
    assert compare_series(r, samples([0., 0., 0.]), kind)["criteria_met"]
    assert not compare_series(r, samples([.5, 1., 1.]), kind)["criteria_met"]
    assert not compare_series(r, samples([1., 1., -1.]), kind)["criteria_met"]
    assert not compare_series(r, samples([1., 1.]), kind)["criteria_met"]
    tiny = compare_series(r, samples([0, 1e-10, 2e-10]), kind)
    assert tiny["criteria_met"]
    assert tiny["levels"][0]["change_relative"] is None
    assert tiny["levels"][1]["change_limit_m"] == pytest.approx(1e-8 + .01 * 1e-10)


def test_repeated_mesh_or_actual_increment_not_resolution_evidence():
    r = request()
    assert not compare_series(r, samples([1, 1, 1], elements=(10, 10, 40)), "mesh")["criteria_met"]
    assert not compare_series(r, samples([1, 1, 1], caps=(.125, .125, .125)), "increment")["criteria_met"]


def test_load_weighted_monitor_matches_surface_polynomial_and_node_permutation():
    fixture = Path(__file__).parent / "fixtures/nonlinear_native/plastic/request.json"
    original = SolidMesh.model_validate(json.loads(fixture.read_text())["case"]["mesh"])
    permutation = np.random.default_rng(6).permutation(len(original.nodes))
    reverse = np.argsort(permutation)
    permuted = original.model_dump()
    permuted.update(nodes=np.asarray(original.nodes)[permutation].tolist(),
                    tetrahedra=reverse[np.asarray(original.tetrahedra)].tolist())
    for mesh in (original, SolidMesh.model_validate(permuted)):
        case = solid_preset(mesh, "tension", 123.0)
        x = np.asarray(mesh.nodes)
        u = np.zeros_like(x)
        u[:, 0] = 1.2 + 2*x[:, 1] + 3*x[:, 2] + 5*x[:, 1]**2
        # Exact rectangular face average of the prescribed quadratic test field.
        expected = 1.2 + 2 * .03 / 2 + 3 * .02 / 2 + 5 * .03**2 / 3
        assert end_displacement(case, dict(displacement_m=u), "tension") == pytest.approx(expected, rel=1e-12)


def test_pre_cancel_retains_failed_archive_without_running_native(tmp_path, monkeypatch):
    import anvil.nonlinear_studies as module

    event = threading.Event()
    event.set()
    monkeypatch.setattr(module, "calculix_executable", lambda *_: pytest.fail("Cancelled study must not discover solver"))
    with pytest.raises(NativeCheckError, match="cancelled") as exc:
        run_nonlinear_study(request(), tmp_path, cancel_event=event)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert report["status"] == "cancelled"
    assert not report["completed"] and not report["passed"]
    assert not report["mesh_records"] and not report["increment_records"]
    assert report["files"].keys() == {"request.json"}


def test_missing_solver_retains_diagnostics(tmp_path, monkeypatch):
    import anvil.nonlinear_studies as module

    def unavailable(*_):
        raise CaseError("No solver installed")
    monkeypatch.setattr(module, "calculix_executable", unavailable)
    with pytest.raises(NativeCheckError, match="No solver") as exc:
        run_nonlinear_study(request(), tmp_path)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert not report["completed"] and report["status"] == "failed"


def test_native_failure_or_midway_cancel_stops_future_levels(tmp_path, monkeypatch):
    import anvil.nonlinear_studies as module
    import anvil.nonlinear_study_archives as archives

    r, calls, event = request(), [], threading.Event()
    monkeypatch.setattr(module, "calculix_executable", lambda *_: "ccx")
    def mesh(geometry, root, **options):
        assert options["cancel_event"] is event
        calls.append("mesh")
        event.set()
        return root / "solid-mesh-test"
    monkeypatch.setattr(module, "mesh_solid", mesh)
    monkeypatch.setattr(archives, "read_study_mesh", lambda *_: object())
    monkeypatch.setattr(module, "solve_nonlinear", lambda *_args, **_kw: pytest.fail("Cancelled before solve"))
    with pytest.raises(NativeCheckError, match="cancelled") as exc:
        run_nonlinear_study(r, tmp_path, cancel_event=event)
    assert calls == ["mesh"]
    assert json.loads((exc.value.directory / "run.json").read_text())["status"] == "cancelled"


def test_worker_accepts_completed_criteria_not_met_but_rejects_different_request(tmp_path, monkeypatch):
    from anvil.solid_jobs import solid_worker
    import anvil.nonlinear_studies as studies
    import anvil.nonlinear_study_archives as archives
    from anvil.io import case_digest

    r, event = request(), threading.Event()
    seen = []
    def run(value, root, **options):
        seen.append((value, root, options))
        return tmp_path, dict(completed=True, passed=False)
    monkeypatch.setattr(studies, "run_nonlinear_study", run)
    loaded = dict(report=dict(request_sha256=case_digest(r), completed=True, passed=False))
    monkeypatch.setattr(archives, "read_nonlinear_study", lambda *_: loaded)
    messages = queue.Queue()
    solid_worker(messages, "nonlinear-study", r, tmp_path, dict(cancel_event=event))
    assert messages.get() == ("nonlinear-study", tmp_path, loaded, None)
    assert seen[0][2]["cancel_event"] is event
    loaded["report"]["request_sha256"] = "0" * 64
    solid_worker(messages, "nonlinear-study", r, tmp_path, {})
    assert isinstance(messages.get()[3], NativeCheckError)
