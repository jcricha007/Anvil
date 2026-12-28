import csv
import json
import shutil
import numpy as np
import pytest
from anvil.models import CaseError
from anvil.io import case_digest
from anvil.engineering_runs import seal_run
from anvil.nonlinear_study_archives import seal_study
from anvil.structural_project_runs import (
    read_structural_project_run,
    export_structural_project_csv,
    export_structural_project_vtu,
)
from anvil.structural_projects import StructuralProject
from anvil.displacement import DisplacementRequest
from structural_project_test_support import extract_project

pytest.importorskip("pyccx")


def test_native_replay_force_signs_work_and_curves(tmp_path):
    loaded = read_structural_project_run(extract_project(tmp_path))
    rows = loaded["result"]["rows"]
    stiffness = 0.02**2 / (0.04 / 70e9 + 0.04 / 210e9)
    for r in rows:
        if r["case"] == "Force":
            continue
        bc = next(b for b in r["boundaries"] if b["name"] == "Actuator")
        u = bc["displacement_m"][0]
        force = 200 * r["factor"] if r["case"] == "Mixed" else 0
        assert bc["reaction_n"][0] == pytest.approx(stiffness * u - force, rel=2e-6)
        assert r["strain_energy_j"] == pytest.approx(0.5 * stiffness * u * u, rel=2e-6)
        assert r["applied_force_work_j"] == pytest.approx(0.5 * force * u, abs=1e-12)
        assert r["strain_energy_j"] == pytest.approx(
            r["applied_force_work_j"] + r["prescribed_reaction_work_j"], rel=2e-6
        )
    assert rows[1]["strain_energy_j"] / rows[0]["strain_energy_j"] == pytest.approx(4)
    assert rows[3]["strain_energy_j"] == pytest.approx(rows[1]["strain_energy_j"])
    assert all(r["passed"] for r in rows)


@pytest.mark.parametrize(
    "mutation",
    [
        "status",
        "status_bool",
        "factor_bool",
        "order",
        "missing_child",
        "duplicate_child",
        "factor",
        "path",
        "extra",
        "resealed_extra",
        "linked",
        "summary",
        "material",
        "target",
        "deck",
        "native",
        "raw",
        "fields",
        "child_checks",
        "solver_identity",
        "selected_mesh",
    ],
)
def test_tamper_refused_even_resealed(tmp_path, mutation):
    root = extract_project(tmp_path)
    report = json.loads((root / "run.json").read_text())
    child = root / report["records"][0]["directory"]
    childreport = json.loads((child / "run.json").read_text())
    if mutation == "status":
        report["status"] = "cancelled"
    elif mutation == "status_bool":
        report["passed"] = 1
    elif mutation == "factor_bool":
        report["records"][1]["factor"] = True
    elif mutation == "order":
        report["records"].reverse()
    elif mutation == "missing_child":
        report["records"].pop()
    elif mutation == "duplicate_child":
        report["records"][1]["directory"] = report["records"][0]["directory"]
    elif mutation == "factor":
        report["records"][0]["factor"] = 0.7
    elif mutation == "path":
        report["records"][0]["directory"] = "../elsewhere"
    elif mutation == "extra":
        (root / "extra.txt").write_text("unlisted")
    elif mutation == "resealed_extra":
        (root / "extra.txt").write_text("listed but unrelated")
    elif mutation == "linked":
        file = child / "native/model.dat"
        external = tmp_path / "external.dat"
        file.rename(external)
        try:
            file.symlink_to(external)
        except OSError:
            pytest.skip("Platform does not allow symbolic links")
    elif mutation == "summary":
        data = json.loads((root / "result.json").read_text())
        data["rows"][0]["boundaries"][-1]["reaction_n"][0] *= 1.1
        (root / "result.json").write_text(json.dumps(data))
    elif mutation in {"material", "selected_mesh"}:
        data = json.loads((root / "request.json").read_text())
        if mutation == "material":
            data["bodies"][0]["material"]["young_modulus_pa"] *= 1.1
        else:
            data["selections"]["xmax"] = data["selections"]["ymax"]
        # Rebinding the root cannot change the already native-checked child.
        if mutation == "material":
            report["request_sha256"] = case_digest(
                StructuralProject.model_validate(data)
            )
        (root / "request.json").write_text(json.dumps(data))
    elif mutation == "target":
        data = json.loads((child / "request.json").read_text())
        data["prescribed"][0]["value_m"] *= 1.1
        childreport["request_sha256"] = case_digest(
            DisplacementRequest.model_validate(data)
        )
        (child / "request.json").write_text(json.dumps(data))
        seal_run(child, childreport)
    elif mutation == "deck":
        p = child / "native/model.inp"
        p.write_bytes(
            p.read_bytes().replace(b"2.500000000000e-06", b"3.500000000000e-06")
        )
        seal_run(child, childreport)
    elif mutation == "native":
        (child / "native/model.dat").write_text("truncated")
        seal_run(child, childreport)
    elif mutation in {"raw", "fields"}:
        p = child / ("native-results.json" if mutation == "raw" else "result.json")
        data = json.loads(p.read_text())
        data["displacement_m"][0][0] += 0.001
        p.write_text(json.dumps(data))
        seal_run(child, childreport)
    elif mutation == "child_checks":
        childreport["checks"]["virtual_work_relative"] = 0.1
        seal_run(child, childreport)
    elif mutation == "solver_identity":
        childreport["executable_sha256"] = "f" * 64
        seal_run(child, childreport)
    if mutation not in {"extra", "linked"}:
        seal_study(root, report)
    with pytest.raises((ValueError, RuntimeError)):
        read_structural_project_run(root)


def test_portable_exports_and_stale_rejection(tmp_path):
    root = extract_project(tmp_path)
    loaded = read_structural_project_run(root)
    copy = tmp_path / "moved"
    shutil.copytree(root, copy)
    shutil.rmtree(root)
    checked = read_structural_project_run(copy)
    assert checked["result"] == loaded["result"]
    out = export_structural_project_csv(
        copy, tmp_path / "csv", expected_report=loaded["report"]
    )
    rows = list(csv.DictReader((out / "boundary-response.csv").open()))
    assert any(r["boundary"] == "Actuator" and r["prescribed_uy_m"] == "" for r in rows)
    pv = pytest.importorskip("pyvista")
    file = export_structural_project_vtu(copy, tmp_path / "selected.vtu", row=3)
    grid = pv.read(file)
    child = checked["children"][3]
    np.testing.assert_array_equal(grid.points, child["case"].mesh.nodes)
    np.testing.assert_array_equal(
        grid["displacement_m"], child["result"]["displacement_m"]
    )
    np.testing.assert_array_equal(
        grid.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"].reshape(-1, 4, 6),
        child["result"]["ip_stress_pa"],
    )
    assert "ip_von_mises_pa" not in grid.point_data
    with pytest.raises(CaseError, match="outside"):
        export_structural_project_csv(copy, copy / "csv")
    with pytest.raises(CaseError, match="new"):
        export_structural_project_vtu(copy, file)
    report = checked["report"]
    report = dict(report, application_version="changed")
    (copy / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="changed"):
        export_structural_project_csv(copy, tmp_path, expected_report=loaded["report"])
