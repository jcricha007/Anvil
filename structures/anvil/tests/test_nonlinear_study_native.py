"""Opt-in real Gmsh/CalculiX studies, physical limits and archive replay failures."""

import csv
import json
import os
from pathlib import Path
import shutil
import pytest
from anvil.models import CaseError
from anvil.nonlinear_studies import NonlinearStudyRequest, run_nonlinear_study
from anvil.nonlinear_study_archives import read_nonlinear_study, export_nonlinear_study_csv, seal_study, checked_study_snapshot

pytestmark = pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE") or os.environ.get("ANVIL_GMSH_TEST") != "1",
    reason="Set ANVIL_CALCULIX_EXECUTABLE and ANVIL_GMSH_TEST=1 for native nonlinear studies",
)


@pytest.fixture(scope="module")
def qualified(tmp_path_factory):
    from anvil.nonlinear_study_acceptance import nonlinear_study_acceptance

    folder, report = nonlinear_study_acceptance(tmp_path_factory.mktemp("native-study"))
    assert report["passed"], report
    return [read_nonlinear_study(folder / row["directory"]) for row in report["studies"]]


def test_native_studies_reach_analytical_limits_and_refine_both_axes(qualified):
    for loaded in qualified:
        results = loaded["results"]
        assert results["criteria_met"] and results["unique_native_solves"] == 5
        for kind in ("mesh", "increment"):
            assert len(results[kind]["levels"]) == 3
            assert all(r["within_tolerance"] and r["resolution_increased"] for r in results[kind]["levels"][1:])
        mesh = results["mesh"]["levels"]
        increments = results["increment"]["levels"]
        assert len({r["mesh_directory"] for r in increments}) == 1
        assert {r["increment_cap"] for r in mesh} == {.125}
        assert mesh[-1]["run_directory"] == increments[-1]["run_directory"]
    assert qualified[0]["results"]["mesh"]["levels"][-1]["end_displacement_m"] == pytest.approx(.006, rel=1e-4)
    assert qualified[1]["results"]["mesh"]["levels"][-1]["max_equivalent_plastic_strain"] > .001


@pytest.mark.parametrize("tamper", ["native", "child_report", "missing_child_report_inventory", "derived", "cap", "unsafe_path", "extra_file"])
def test_native_study_tamper_refused(qualified, tmp_path, tamper):
    source = qualified[0]
    destination = tmp_path / "study"
    shutil.copytree(source["directory"], destination)
    report = json.loads((destination / "run.json").read_text())
    child = report["mesh_records"][0]["run_directory"]
    if tamper == "native":
        (destination / child / "native/model.dat").write_text("changed")
    elif tamper == "child_report":
        (destination / child / "run.json").write_text("{}")
    elif tamper == "missing_child_report_inventory":
        del report["files"][child + "/run.json"]
    elif tamper == "derived":
        report["results"]["mesh"]["levels"][0]["end_displacement_m"] *= 2
    elif tamper == "cap":
        # Rehashing the outer request cannot make native children fit new controls.
        from anvil.io import case_digest
        request = source["request"].model_copy(deep=True)
        request.increment_caps = [.6, .3, .125]
        (destination / "request.json").write_text(request.model_dump_json())
        report["request_sha256"] = case_digest(request)
        seal_study(destination, report)
    elif tamper == "unsafe_path":
        report["files"]["../escape"] = "0" * 64
    else:
        (destination / "unlisted.txt").write_text("not inventoried")
    (destination / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError):
        read_nonlinear_study(destination)


def test_checked_csv_and_snapshot_identity(qualified, tmp_path):
    loaded = qualified[0]
    output = export_nonlinear_study_csv(loaded["directory"], tmp_path, expected_report=loaded["report"])
    with (output / "mesh.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and float(rows[-1]["end_displacement_m"]) == pytest.approx(.006)
    with pytest.raises(CaseError, match="outside"):
        export_nonlinear_study_csv(loaded["directory"], loaded["directory"] / "exports")
    changed = dict(loaded["report"], application_version="changed")
    with pytest.raises(CaseError, match="changed since review"):
        checked_study_snapshot(loaded["directory"], changed)


def test_completed_but_tolerance_not_met_is_reviewable(qualified, tmp_path):
    from anvil.io import case_digest
    from anvil.nonlinear_study_archives import derive_study

    loaded = qualified[0]
    destination = tmp_path / "strict-study"
    shutil.copytree(loaded["directory"], destination)
    data = loaded["request"].model_dump()
    data.update(tolerance_relative=1e-12, tolerance_absolute_m=0)
    request = NonlinearStudyRequest.model_validate(data)
    # Study tolerance is a postprocessing policy; native requests remain identical.
    (destination / "request.json").write_text(request.model_dump_json())
    report = json.loads((destination / "run.json").read_text())
    report["request_sha256"] = case_digest(request)
    report["results"] = derive_study(destination, request, report)
    assert not report["results"]["criteria_met"]
    report.update(passed=False, status="criteria_not_met")
    seal_study(destination, report)
    checked = read_nonlinear_study(destination)
    assert checked["report"]["completed"] and not checked["report"]["passed"]


def test_native_cylinder_cantilever_study(tmp_path):
    from anvil.solids import SolidGeometry

    request = NonlinearStudyRequest(
        geometry=SolidGeometry(shape="cylinder", length_m=.06, radius_m=.015, mesh_size_m=.02),
        mode="cantilever", force_n=-1000, tolerance_relative=.05,
    )
    path, report = run_nonlinear_study(request, tmp_path)
    loaded = read_nonlinear_study(path)
    assert report["completed"] and loaded["results"]["criteria_met"]
    assert loaded["results"]["mesh"]["levels"][-1]["end_displacement_m"] < 0
