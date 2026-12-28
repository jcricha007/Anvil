import csv
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from pydantic import ValidationError

from anvil import CaseError, solve_case, summarize_result
from anvil.cases import PlateDefinition, rectangular_case
from anvil.cli import main
from anvil.io import export_run, export_study, read_case
from anvil.reporting import support_band_mask
from anvil.studies import StudyRequest, StudyResult, relative_change, run_mesh_study

pytest.importorskip("solidspy")


@pytest.fixture(scope="module")
def cantilever_study():
    pytest.importorskip("solidspy")
    return run_mesh_study(StudyRequest())


@pytest.fixture
def tension_request():
    return StudyRequest(plate=PlateDefinition(nx=2, ny=1, mode="tension", force_n=1000),
                        max_levels=3, tolerance_relative=1e-8)


def test_default_study_reproduces_independent_mesh_refinement(cantilever_study):
    run = cantilever_study
    assert run.report.stop_reason == "tolerance_met"
    assert len(run.report.levels) == 4
    expected = [0.13284004975, 0.14406761585, 0.14727511445, 0.14813562313]
    np.testing.assert_allclose([r.max_displacement_m*1000 for r in run.report.levels], expected, rtol=1e-8)
    last = run.report.levels[-1]
    assert last.tip_displacement_m*1000 == pytest.approx(-0.14648761776, rel=1e-8)
    assert last.metric_change_relative < 0.01
    assert run.report.levels[-2].metric_change_relative > 0.01
    assert last.global_max_von_mises_pa > run.report.levels[-2].global_max_von_mises_pa*1.1
    assert any("increasing in the support band" in note for note in run.report.warnings)
    for case, result, row in zip(run.cases, run.results, run.report.levels):
        assert sum(f.fy_n for f in case.loads) == pytest.approx(-100)
        assert case.material.young_modulus_pa == 70e9
        assert case.thickness_m == 0.005
        assert row.strain_energy_j == pytest.approx(0.5*(-100)*row.tip_displacement_m, rel=1e-10)
        assert row.force_balance_relative < 1e-7
        assert row.moment_balance_relative < 1e-7


def test_summary_components_and_spatial_filter(cantilever_study):
    case, result = cantilever_study.cases[0], cantilever_study.results[0]
    summary = summarize_result(case, result, support_exclusion_distance_m=0.02)
    assert summary.max_displacement_node == 24
    assert summary.max_displacement_location_m == (0.5, 0.0)
    assert summary.displacement_at_max_node_m[0]*1000 == pytest.approx(-0.01922027682, rel=1e-8)
    assert summary.max_abs_uy_m*1000 == pytest.approx(0.13144222981, rel=1e-8)
    assert summary.global_peak_in_support_band
    assert summary.away_from_supports_max_von_mises_pa < summary.global_max_von_mises_pa
    assert summary.excluded_elements + summary.included_elements == len(case.triangles)
    assert result.max_von_mises_pa == summary.global_max_von_mises_pa
    unfiltered = summarize_result(case, result, support_exclusion_distance_m=0)
    assert unfiltered.excluded_elements == 0
    assert unfiltered.away_from_supports_max_von_mises_pa == result.max_von_mises_pa
    excluded = summarize_result(case, result, support_exclusion_distance_m=10)
    assert excluded.included_elements == 0
    assert excluded.away_from_supports_max_von_mises_pa is None
    assert excluded.away_from_supports_peak_element is None


def test_support_band_uses_continuous_boundary_not_just_nodes():
    case = rectangular_case(length_m=0.1, height_m=1, nx=1, ny=1)
    np.testing.assert_array_equal(support_band_mask(case, 0.04), [False, True])
    np.testing.assert_array_equal(support_band_mask(case, 1e200), [True, True])


@pytest.mark.parametrize("distance", [-1, float("nan"), float("inf")])
def test_invalid_band_rejected(distance):
    with pytest.raises(CaseError):
        support_band_mask(rectangular_case(nx=1, ny=1), distance)


def test_stale_or_incomplete_results_rejected(cantilever_study):
    case = cantilever_study.cases[0].model_copy(deep=True)
    result = cantilever_study.results[0].model_copy(deep=True)
    result.displacement_m.pop()
    with pytest.raises(CaseError, match="array lengths"):
        summarize_result(case, result)
    case.name = "Edited"
    with pytest.raises(CaseError, match="different case"):
        summarize_result(case, cantilever_study.results[0])


def test_exact_tension_requires_three_levels_and_preserves_energy(tension_request):
    run = run_mesh_study(tension_request)
    assert run.report.stop_reason == "tolerance_met"
    assert len(run.report.levels) == 3
    exact = 1000*0.5/(70e9*0.1*0.005)
    for row in run.report.levels:
        assert row.tip_displacement_m == pytest.approx(exact, rel=1e-10)
        assert row.strain_energy_j == pytest.approx(0.5*1000*exact, rel=1e-10)


def test_level_limit_is_not_reported_as_tolerance_met():
    run = run_mesh_study(StudyRequest(plate=PlateDefinition(nx=2, ny=1), max_levels=3, tolerance_relative=1e-10))
    assert run.report.stop_reason == "level_limit"
    assert run.report.levels[-1].metric_change_relative > 1e-10


def test_mesh_budget_checked_before_next_solve(cantilever_study):
    class CachedBackend:
        calls = 0
        def solve(self, case):
            self.calls += 1
            assert case == cantilever_study.cases[-1]
            return cantilever_study.results[-1]
    backend = CachedBackend()
    run = run_mesh_study(StudyRequest(plate=PlateDefinition(nx=192, ny=48)), backend=backend)
    assert backend.calls == 1
    assert run.report.stop_reason == "mesh_limit"
    assert len(run.report.levels) == 1


def test_cancel_before_or_after_first_solve_retains_only_completed_levels(tension_request):
    event = Event()
    event.set()
    before = run_mesh_study(tension_request, cancelled=event.is_set)
    assert before.report.stop_reason == "cancelled"
    assert before.report.levels == []
    event.clear()
    after = run_mesh_study(tension_request, cancelled=event.is_set, progress=lambda _: event.set())
    assert after.report.stop_reason == "cancelled"
    assert len(after.report.levels) == len(after.cases) == len(after.results) == 1


def test_request_and_progress_are_isolated_snapshots(tension_request):
    def progress(row):
        row.tip_displacement_m = 42
        tension_request.plate.force_n = 1
    run = run_mesh_study(tension_request, progress=progress)
    assert run.report.request.plate.force_n == 1000
    assert run.report.levels[-1].tip_displacement_m != 42


def test_zero_metric_is_finite_and_explicitly_qualified(tension_request):
    request = tension_request.model_copy(deep=True)
    request.plate.force_n = 0
    run = run_mesh_study(request)
    assert run.report.stop_reason == "tolerance_met"
    assert run.report.levels[-1].metric_change_relative == 0
    assert any("metric is zero" in note for note in run.report.warnings)
    assert relative_change(0, 0) == 0
    assert relative_change(0, 1) == 1
    assert relative_change(-2, -1) == 0.5


@pytest.mark.parametrize("update", [{"metric": "global_max_von_mises_pa"}, {"max_levels": 2},
                                    {"max_levels": True}, {"tolerance_relative": 0},
                                    {"tolerance_relative": float("nan")}, {"support_exclusion_distance_m": -1},
                                    {"plate": {"nx": 50000}}, {"schema_version": "2.0"}])
def test_bad_study_requests_fail(update):
    with pytest.raises(ValidationError):
        StudyRequest.model_validate(update)


def test_false_tolerance_claim_rejected(tension_request):
    run = run_mesh_study(tension_request, cancelled=lambda: True)
    data = run.report.model_dump()
    data["stop_reason"] = "tolerance_met"
    with pytest.raises(ValidationError, match="at least three"):
        StudyResult.model_validate(data)


def test_study_archive_is_reproducible_and_complete(tmp_path, tension_request):
    run = run_mesh_study(tension_request)
    folder = export_study(run, tmp_path)
    report = StudyResult.model_validate_json((folder/"study.json").read_text(encoding="utf-8"))
    assert report == run.report
    index = json.loads((folder/"levels.json").read_text(encoding="utf-8"))
    assert len(index) == 3
    for entry, case in zip(index, run.cases):
        child = folder/entry["directory"]
        assert read_case(child/"case.json") == case
        assert json.loads((child/"summary.json").read_text(encoding="utf-8"))["case_sha256"] == entry["case_sha256"]
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest() == digest
    with (folder/"study.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3
    assert float(rows[-1]["tip_displacement_m"]) == report.levels[-1].tip_displacement_m


def test_archive_rejects_tampered_recipe_or_metrics(tmp_path, tension_request):
    run = run_mesh_study(tension_request)
    for kind in ("recipe", "metric", "count"):
        changed = deepcopy(run)
        if kind == "recipe":
            changed.report.request.plate.force_n = 2
        elif kind == "metric":
            changed.report.levels[0].tip_displacement_m = 42
        else:
            changed.results.pop()
        with pytest.raises(CaseError):
            export_study(changed, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_summary_is_exported_with_checksums(tmp_path, cantilever_study):
    folder = export_run(cantilever_study.cases[0], cantilever_study.results[0], tmp_path,
                        support_exclusion_distance_m=0.02)
    summary = json.loads((folder/"summary.json").read_text(encoding="utf-8"))
    assert summary["support_exclusion_distance_m"] == 0.02
    assert "summary.json" in json.loads((folder/"manifest.json").read_text(encoding="utf-8"))["files"]


@pytest.mark.parametrize("default_encoding", ["utf-8", "cp1252"])
def test_cli_study_and_displacement_components(tmp_path, tension_request, capsys, monkeypatch, default_encoding):
    # Emulate both platform defaults, even when the executor runs in UTF-8 mode.
    original_read, original_write = Path.read_text, Path.write_text
    def read_text(path, encoding=None, errors=None):
        return original_read(path, encoding=encoding or default_encoding, errors=errors)
    def write_text(path, data, encoding=None, errors=None, newline=None):
        return original_write(path, data, encoding=encoding or default_encoding, errors=errors, newline=newline)
    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Path, "write_text", write_text)
    path = tmp_path/"study.json"
    path.write_text(tension_request.model_dump_json(), encoding="utf-8")
    assert main(["converge", str(path), "--output", str(tmp_path/"runs")]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["stop_reason"] == "tolerance_met"
    assert payload["completed_levels"] == 3
    case = tmp_path/"case.json"
    case.write_text(tension_request.plate.to_case().model_dump_json(), encoding="utf-8")
    assert main(["solve", str(case), "--output", str(tmp_path/"runs"), "--support-band", "0.02"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["max_abs_ux_m"] > 0
    assert payload["support_exclusion_distance_m"] == 0.02
    path.write_text('{"metric":"stress"}', encoding="utf-8")
    assert main(["converge", str(path)]) == 2


def test_new_plots_keep_signed_components_and_handle_empty_stress_region(tmp_path, cantilever_study):
    pytest.importorskip("matplotlib")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from anvil.plotting import draw_case, draw_study
    case, result = cantilever_study.cases[0], cantilever_study.results[0]
    figure = Figure(figsize=(10, 4))
    FigureCanvasAgg(figure)
    for field in ("Displacement X", "Displacement Y"):
        ax = draw_case(figure, case, result, field=field)
        # The scalar field must contain signed displacement, not its magnitude.
        values = next(c.get_array() for c in ax.collections if c.get_array() is not None)
        assert np.min(values) < 0
        figure.savefig(tmp_path/f"{field[-1]}.png")
    draw_case(figure, case, result, field="Von Mises outside support band", support_exclusion_distance_m=10)
    figure.savefig(tmp_path/"all-excluded.png")
    draw_study(figure, cantilever_study.report)
    figure.savefig(tmp_path/"history.png")
    assert all(p.stat().st_size > 5000 for p in tmp_path.glob("*.png"))
