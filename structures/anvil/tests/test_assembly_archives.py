"""Replay, tampering, snapshots and lossless body/IP exports."""

import csv
import json
from pathlib import Path
import shutil
import numpy as np
import pytest
from anvil.assembly_archives import read_assembly_run, export_assembly_csv, export_assembly_vtu
from anvil.assembly_review import AssemblyReview
from anvil.assembly_scene import scene_meshes
from anvil.engineering_runs import seal_run
from anvil.models import CaseError

FIXTURE = Path(__file__).parent / "fixtures/assembly_native/two_material"
pytest.importorskip("pyccx")


@pytest.mark.parametrize("mutation", ["native", "result", "body_force", "bond_force", "material", "deck", "inventory", "extra", "linked", "status", "checks"])
def test_tamper_even_when_resealed(tmp_path, mutation):
    root = tmp_path / "archive"
    shutil.copytree(FIXTURE, root)
    report = json.loads((root / "run.json").read_text())
    if mutation == "native": (root / "native/model.dat").write_text("truncated")
    elif mutation in {"result", "body_force", "bond_force"}:
        data = json.loads((root / "result.json").read_text())
        if mutation == "result": data["displacement_m"][0][0] += 1
        elif mutation == "body_force": data["bodies"][0]["interface_force_n"][0] *= 2
        else: data["bonds"][0]["force_on_a_n"][0] *= 2
        (root / "result.json").write_text(json.dumps(data))
    elif mutation == "material":
        data = json.loads((root / "request.json").read_text())
        data["bodies"][1]["material"]["young_modulus_pa"] *= 2
        from anvil.assemblies import BondedAssemblyCase
        from anvil.io import case_digest
        report["request_sha256"] = case_digest(BondedAssemblyCase.model_validate(data))
        (root / "request.json").write_text(json.dumps(data))
    elif mutation == "deck": (root / "native/model.inp").write_text("*HEADING\nchanged\n")
    elif mutation == "inventory":
        del report["files"]["native/model.dat"]
    elif mutation == "extra": (root / "unlisted.txt").write_text("extra")
    elif mutation == "linked":
        target = root / "native/model.dat"
        external = tmp_path / "external.dat"
        target.rename(external)
        try: target.symlink_to(external)
        except OSError: pytest.skip("Platform does not allow symbolic links")
    elif mutation == "status": report["status"] = "cancelled"
    else: report["checks"]["constitutive_relative"] = .9
    if mutation not in {"inventory", "extra", "linked"}:
        seal_run(root, report)
    else:
        (root / "run.json").write_text(json.dumps(report))
    with pytest.raises((CaseError, RuntimeError)):
        read_assembly_run(root)


def test_csv_vtu_snapshot_and_immutable_destinations(tmp_path):
    loaded = read_assembly_run(FIXTURE)
    output = export_assembly_csv(FIXTURE, tmp_path)
    rows = list(csv.DictReader((output / "integration-points.csv").open()))
    assert len(rows) == 4*len(loaded["case"].mesh.tetrahedra)
    assert {r["body"] for r in rows} == {"left", "right"}
    forces = list(csv.DictReader((output / "bond-node-forces.csv").open()))
    assert sum(float(row["a_fx_n"]) for row in forces) == pytest.approx(1000)
    assert sum(float(row["b_fx_n"]) for row in forces) == pytest.approx(-1000)
    with pytest.raises(CaseError, match="outside"):
        export_assembly_csv(FIXTURE, FIXTURE / "export")
    with pytest.raises(CaseError, match="changed"):
        export_assembly_csv(FIXTURE, tmp_path, expected_report=dict(loaded["report"], timeout_s=17))
    pv = pytest.importorskip("pyvista")
    file = export_assembly_vtu(FIXTURE, tmp_path / "assembly.vtu")
    grid = pv.read(file)
    assert "nodal_stress_pa" not in grid.point_data
    np.testing.assert_array_equal(grid.cell_data["body_index_zero_based"], loaded["result"]["element_body_index"])
    np.testing.assert_allclose(grid.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"].reshape(-1, 4, 6), loaded["result"]["ip_stress_pa"])
    with pytest.raises(CaseError, match="new"):
        export_assembly_vtu(FIXTURE, file)


def test_review_copies_scale_and_ip_location(tmp_path):
    review = AssemblyReview(FIXTURE)
    bodies = review.bodies
    bodies[0]["material"]["young_modulus_pa"] = 1
    assert review.bodies[0]["material"]["young_modulus_pa"] == 70e9
    base, scaled = review.spatial_data(0), review.spatial_data(100)
    for key in ["ip_stress_pa", "ip_von_mises_pa", "displacement_m", "ip_displacement_m", "body_index"]:
        np.testing.assert_array_equal(base[key], scaled[key])
    np.testing.assert_allclose(scaled["ip_display_m"], base["ip_reference_m"] + 100*base["ip_displacement_m"])
    # Independent affine bar interpolation at the physical quadrature locations.
    x = base["ip_reference_m"][:, :, 0]
    expected = 2.5e6*(np.minimum(x, .04)/70e9 + np.maximum(x-.04, 0)/210e9)
    np.testing.assert_allclose(base["ip_displacement_m"][:, :, 0], expected, rtol=2e-6, atol=1e-12)
    for invalid in (True, -1, float("nan"), float("inf"), 1e7):
        with pytest.raises(CaseError): review.spatial_data(invalid)
    pytest.importorskip("pyvista")
    grid, points = scene_meshes(scaled)
    assert grid.n_cells*4 == points.n_points
    assert "ip_von_mises_pa" not in grid.point_data
    np.testing.assert_array_equal(points["body_index"], np.repeat(base["body_index"], 4))
    np.testing.assert_array_equal(points["ip_von_mises_pa"], base["ip_von_mises_pa"].ravel())


def test_changed_disk_blocks_review_export(tmp_path):
    root = tmp_path / "archive"
    shutil.copytree(FIXTURE, root)
    review = AssemblyReview(root)
    report = json.loads((root / "run.json").read_text())
    report["timeout_s"] = 17
    (root / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="changed"):
        review.export_csv(tmp_path)
