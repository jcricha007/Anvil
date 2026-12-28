"""Desktop review uses native replay, never solver execution or cached exports."""

import csv
import json
from pathlib import Path
import shutil
import numpy as np
import pytest
from anvil.models import CaseError
from anvil.nonlinear_review import NonlinearReview

FIXTURES = Path(__file__).parent / "fixtures/nonlinear_native"


@pytest.fixture
def review():
    pytest.importorskip("pyccx")
    return NonlinearReview(FIXTURES / "plastic")


def test_summary_matches_native_fixture_and_returns_copies(review):
    expected = json.loads((FIXTURES / "plastic/result.json").read_text())
    assert review.increment_count == 2
    for i, frame in enumerate(expected["frames"], 1):
        row = review.summary(i)
        assert row["load_factor"] == frame["load_factor"]
        assert row["max_displacement_m"] == pytest.approx(np.linalg.norm(frame["displacement_m"], axis=1).max())
        assert row["max_ip_von_mises_pa"] == pytest.approx(np.max(frame["ip_von_mises_pa"]))
        assert row["max_equivalent_plastic_strain"] == pytest.approx(np.max(frame["ip_equivalent_plastic_strain"]))
        row["checks"].clear()
        assert review.summary(i)["checks"]
        convergence = review.convergence(i)
        assert convergence == [r for r in expected["convergence_history"] if r["increment"] == i]
        convergence[0]["attempt"] = 999
        assert review.convergence(i)[0]["attempt"] != 999
        iterations = review.iterations(i)
        assert iterations == [r for r in expected["iteration_history"] if r["increment"] == i]
        iterations[0].clear()
        assert review.iterations(i)[0]
    assert any("not general constitutive" in w for w in review.warnings)


@pytest.mark.parametrize("increment", [0, 3, -1, True, 1.0, "1", None])
def test_invalid_increment_refused(review, increment, tmp_path):
    for method in [review.summary, review.convergence, review.iterations]:
        with pytest.raises(CaseError, match="accepted increment"):
            method(increment)
    with pytest.raises(CaseError, match="accepted increment"):
        review.export_vtu(tmp_path / "not-created.vtu", increment)
    assert not (tmp_path / "not-created.vtu").exists()


def test_review_and_exports_preserve_source_and_selection(review, tmp_path):
    source = review.directory
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    exported = review.export_csv(tmp_path)
    with (exported / "increments.csv").open() as stream:
        assert [float(row["load_factor"]) for row in csv.DictReader(stream)] == [0.5, 1.0]
    assert before == {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    with pytest.raises(CaseError, match="outside"):
        review.export_csv(source / "exports")


def test_selected_increment_vtu(review, tmp_path):
    pv = pytest.importorskip("pyvista")
    output = review.export_vtu(tmp_path / "first.vtu", 1)
    grid = pv.read(output)
    assert grid.field_data["increment"][0] == 1
    assert grid.field_data["load_factor"][0] == 0.5
    assert grid.cell_data["ip_von_mises_pa"].shape[1] == 4


def test_tamper_after_review_cannot_export_stale_checked_data(review, tmp_path):
    copied = tmp_path / "run"
    shutil.copytree(review.directory, copied)
    snapshot = NonlinearReview(copied)
    (copied / "native/model.dat").write_text("changed")
    # Snapshot stays available, but every export must revalidate source bytes.
    assert snapshot.summary(1)["load_factor"] == 0.5
    for export in [lambda: snapshot.export_csv(tmp_path / "csv"),
                   lambda: snapshot.export_vtu(tmp_path / "out.vtu", 1)]:
        with pytest.raises(CaseError, match="checksum"):
            export()
    assert not (tmp_path / "csv").exists()
    assert not (tmp_path / "out.vtu").exists()


@pytest.mark.parametrize("status", ["failed", "export_only", "equilibrium_checks_failed"])
def test_failed_or_export_only_not_reviewable(review, tmp_path, status):
    copied = tmp_path / "run"
    shutil.copytree(review.directory, copied)
    report = json.loads((copied / "run.json").read_text())
    report.update(status=status, passed=False)
    (copied / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="completed checked"):
        NonlinearReview(copied)


def test_no_solver_invocation(monkeypatch):
    pytest.importorskip("pyccx")
    import anvil.solid_nonlinear as solver
    def forbidden(*args, **kwargs):
        pytest.fail("Archive review must not solve")
    monkeypatch.setattr(solver, "solve_nonlinear", forbidden)
    assert NonlinearReview(FIXTURES / "elastic").summary(2)["max_equivalent_plastic_strain"] == 0


def test_valid_archive_replacement_cannot_export_another_snapshot(review, tmp_path):
    copied = tmp_path / 'run'
    shutil.copytree(review.directory, copied)
    snapshot = NonlinearReview(copied)
    shutil.rmtree(copied)
    shutil.copytree(FIXTURES / 'elastic', copied)
    # Replacement is valid on its own, but does not match displayed evidence.
    assert NonlinearReview(copied).request_sha256 != snapshot.request_sha256
    for export in [lambda: snapshot.export_csv(tmp_path / 'csv'),
                   lambda: snapshot.export_vtu(tmp_path / 'out.vtu', 1)]:
        with pytest.raises(CaseError, match='changed since review'):
            export()
    assert not (tmp_path / 'csv').exists()
    assert not (tmp_path / 'out.vtu').exists()
