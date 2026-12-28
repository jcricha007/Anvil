import json
from pathlib import Path
import shutil
import zipfile
import numpy as np
import pytest
from anvil.models import CaseError
from anvil.engineering_runs import seal_run
from anvil.nonlinear_study_archives import seal_study
from anvil.transient_thermal_archives import (
    read_transient_run,
    export_transient_csv,
    export_transient_vtu,
)
from anvil.transient_thermal_studies import (
    read_timestep_study,
    derive_timestep_study,
    export_timestep_csv,
)
from anvil.transient_thermal_review import TransientThermalReview

FIXTURE = Path(__file__).parent / "fixtures/transient_thermal_native/compact-study.zip"


def unpack(parent):
    folder = parent / "study"
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(folder)
    report = json.loads((folder / "run.json").read_bytes())
    return folder, folder / report["records"][0]


@pytest.fixture
def archives(tmp_path):
    return unpack(tmp_path)


def reseal(folder, study=False):
    report = json.loads((folder / "run.json").read_bytes())
    (seal_study if study else seal_run)(folder, report)


def test_complete_native_history_and_study_replay(archives, tmp_path):
    study, path = archives
    r = read_transient_run(path)
    assert r["result"]["passed"] and len(r["result"]["steps"]) == 2
    assert r["result"]["steps"][-1]["stored_energy_change_j"] == pytest.approx(
        3.999729061983239
    )
    s = read_timestep_study(study)
    assert s["result"]["criteria_met"] and [
        r["steps"] for r in s["result"]["rows"]
    ] == [2, 4, 8]
    assert s["result"]["changes"][1]["max_nodal_temperature_change_k"] == pytest.approx(
        0.007019133955793677
    )
    export_transient_csv(path, tmp_path / "history.csv")
    export_timestep_csv(study, tmp_path / "study.csv")
    assert len((tmp_path / "history.csv").read_text().splitlines()) == 5


@pytest.mark.parametrize(
    "mutation",
    [
        "time",
        "missing",
        "duplicate",
        "order",
        "extra",
        "input",
        "result",
        "energy",
        "report",
        "checks",
        "version",
        "failed_log",
        "source",
        "native_field",
    ],
)
def test_resealed_run_mutations_rejected(archives, mutation):
    _, path = archives
    report = json.loads((path / "run.json").read_bytes())
    if mutation in ("time", "duplicate"):
        p = next((path / "native").rglob("*.pvd"))
        import xml.etree.ElementTree as ET

        root = ET.fromstring(p.read_bytes())
        entries = root.findall("./Collection/DataSet")
        if mutation == "time":
            entries[0].set("timestep", "4")
        else:
            entries[1].set("file", entries[0].get("file"))
        p.write_bytes(ET.tostring(root))
    elif mutation == "missing":
        (path / report["temperature_files"][0]).unlink()
    elif mutation == "extra":
        shutil.copyfile(
            path / report["temperature_files"][0], path / "native/mesh/extra.vtu"
        )
    elif mutation == "order":
        report["temperature_files"].reverse()
    elif mutation == "input":
        p = path / "native/case.sif"
        p.write_text(p.read_text().replace("BDF Order = 1", "BDF Order = 2"))
    elif mutation in ("result", "energy"):
        p = path / "result.json"
        d = json.loads(p.read_bytes())
        if mutation == "energy":
            d["steps"][1]["stored_energy_change_j"] += 0.01
        else:
            d["steps"][0]["temperature_k"][0] += 0.01
        p.write_text(json.dumps(d))
    elif mutation == "report":
        report["native_solver_completed"] = False
    elif mutation == "checks":
        report["step_checks"][0]["checks"]["free_heat_residual_w"] = 1
    elif mutation == "version":
        (path / "native/version.stdout.log").write_text("Version: 26.1\n")
    elif mutation == "failed_log":
        p = path / "native/solve.stderr.log"
        p.write_text("ERROR:: failed to converge\n")
    elif mutation == "source":
        p = path / "request.json"
        d = json.loads(p.read_bytes())
        d["bodies"][0]["density_kg_m3"] *= 2
        p.write_text(json.dumps(d))
    else:
        # A different native temperature array with the same mesh still cannot
        # be relabelled as the earlier accepted step.
        shutil.copyfile(
            path / report["temperature_files"][1], path / report["temperature_files"][0]
        )
    seal_run(path, report)
    with pytest.raises(Exception):
        read_transient_run(path)


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "duplicate",
        "order",
        "solver",
        "recipe",
        "comparison",
        "status",
        "extra_child",
    ],
)
def test_resealed_study_mutations_rejected(archives, mutation):
    root, _ = archives
    report = json.loads((root / "run.json").read_bytes())
    if mutation == "missing":
        report["records"].pop()
    elif mutation == "duplicate":
        report["records"][1] = report["records"][0]
    elif mutation == "order":
        report["records"].reverse()
    elif mutation == "solver":
        child = root / report["records"][1]
        d = json.loads((child / "run.json").read_bytes())
        d["executable_sha256"] = "0" * 64
        seal_run(child, d)
    elif mutation == "recipe":
        p = root / "request.json"
        d = json.loads(p.read_bytes())
        d["recipe"]["segments"][0]["conductivity_w_mk"] *= 2
        p.write_text(json.dumps(d))
    elif mutation == "comparison":
        report["results"]["changes"][0]["max_nodal_temperature_change_k"] = 0
    elif mutation == "status":
        report["status"] = "criteria_not_met"
    else:
        shutil.copytree(
            root / report["records"][0], root / "solves/transient-thermal-extra"
        )
    seal_study(root, report)
    with pytest.raises(Exception):
        read_timestep_study(root)


def test_unmet_criteria_are_complete_reviewable_and_exportable(archives, tmp_path):
    from anvil.transient_thermal_studies import TransientThermalStudy
    from anvil.io import case_digest

    root, _ = archives
    plan = TransientThermalStudy.model_validate_json(
        (root / "request.json").read_bytes()
    )
    plan.temperature_limit_k = 1e-5
    (root / "request.json").write_text(plan.model_dump_json(indent=2))
    report = json.loads((root / "run.json").read_bytes())
    report["request_sha256"] = case_digest(plan)
    report["results"] = derive_timestep_study(root, plan, report)
    report.update(status="criteria_not_met", passed=False)
    seal_study(root, report)
    loaded = read_timestep_study(root)
    assert not loaded["result"]["criteria_met"]
    assert export_timestep_csv(root, tmp_path / "unmet.csv").is_file()


def test_snapshot_bound_exports_and_protected_source(archives, tmp_path):
    _, path = archives
    review = TransientThermalReview(path)
    with pytest.raises(CaseError):
        review.export_csv(path / "history.csv")
    data = review.step(1).spatial_data()
    data["temperature_k"][0] = -1
    assert review.step(1).spatial_data()["temperature_k"][0] > 0
    r = json.loads((path / "run.json").read_bytes())
    r["review_note"] = "changed"
    seal_run(path, r)
    with pytest.raises(CaseError, match="changed"):
        review.export_csv(tmp_path / "stale.csv")


def test_linked_inventory_is_rejected(archives, tmp_path):
    root, path = archives
    p = path / "result.json"
    copy = tmp_path / "result.json"
    p.rename(copy)
    try:
        p.symlink_to(copy)
    except OSError:
        pytest.skip("Symbolic-link permission unavailable")
    with pytest.raises(CaseError):
        read_transient_run(path)
    with pytest.raises(CaseError):
        read_timestep_study(root)


def test_selected_time_vtu_is_physical_and_checked(archives, tmp_path):
    pv = pytest.importorskip("pyvista")
    _, path = archives
    out = export_transient_vtu(path, tmp_path / "time.vtu", 2)
    grid = pv.read(out)
    r = read_transient_run(path)["result"]["steps"][1]
    assert grid.field_data["time_s"][0] == 10
    np.testing.assert_allclose(grid.point_data["temperature_k"], r["temperature_k"])
    with pytest.raises(CaseError):
        export_transient_vtu(path, tmp_path / "bad.vtu", 0)
