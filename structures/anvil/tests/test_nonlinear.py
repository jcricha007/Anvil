"""Nonlinear contracts, native-format replay, tamper detection and exports."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import numpy as np
import pytest
from anvil.solid_nonlinear import (
    SolidNonlinearRequest,
    render_nonlinear_deck,
    export_nonlinear_input,
    solve_nonlinear,
)
from anvil.nonlinear_results import convergence_history, nonlinear_result
from anvil.nonlinear_archives import (
    read_nonlinear_run,
    copy_nonlinear_run,
    export_nonlinear_csv,
    export_nonlinear_vtu,
)
from anvil.models import CaseError, SolveError

FIXTURES = Path(__file__).parent / "fixtures/nonlinear_native"


@pytest.fixture
def request_data():
    return json.loads((FIXTURES / "plastic/request.json").read_text())


@pytest.mark.parametrize(
    "key,value",
    [
        ("initial_increment", 0),
        ("initial_increment", float("nan")),
        ("minimum_increment", -1),
        ("initial_increment", 0.6),
        ("minimum_increment", 0.6),
        ("maximum_increment", 1.1),
        ("maximum_increments", True),
        ("maximum_increments", 201),
        ("maximum_increments", 1.5),
        ("timeout_s", 3601),
        ("timeout_s", 0),
        ("kind", "static"),
        ("kinematics", "small_strain"),
        ("unknown", 1),
    ],
)
def test_invalid_request(request_data, key, value):
    request_data[key] = value
    with pytest.raises(ValueError):
        SolidNonlinearRequest.model_validate(request_data)


@pytest.mark.parametrize(
    "curve",
    [
        [{"true_yield_stress_pa": 1, "equivalent_plastic_strain": 0}],
        [
            {"true_yield_stress_pa": 1, "equivalent_plastic_strain": 0.1},
            {"true_yield_stress_pa": 2, "equivalent_plastic_strain": 0.2},
        ],
        [
            {"true_yield_stress_pa": 2, "equivalent_plastic_strain": 0},
            {"true_yield_stress_pa": 1, "equivalent_plastic_strain": 0.1},
        ],
        [
            {"true_yield_stress_pa": 1, "equivalent_plastic_strain": 0},
            {"true_yield_stress_pa": 2, "equivalent_plastic_strain": 0},
        ],
    ],
)
def test_invalid_hardening_curve(request_data, curve):
    request_data["plastic_curve"] = curve
    with pytest.raises(ValueError):
        SolidNonlinearRequest.model_validate(request_data)


def test_pressure_and_zero_load_rejected(request_data):
    request_data["case"]["surface_loads"] = [dict(region="xmax", pressure_pa=1)]
    with pytest.raises(ValueError, match="pressure/follower"):
        SolidNonlinearRequest.model_validate(request_data)
    request_data["case"]["surface_loads"] = []
    with pytest.raises(ValueError, match="nonzero dead forces"):
        SolidNonlinearRequest.model_validate(request_data)


def test_nested_mutation_before_files(request_data, tmp_path):
    r = SolidNonlinearRequest.model_validate(request_data)
    r.case.material.__dict__["young_modulus_pa"] = -1
    with pytest.raises(ValueError):
        solve_nonlinear(r, tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


def test_export_is_not_a_solve(request_data, tmp_path):
    pytest.importorskip("pyccx")
    p = export_nonlinear_input(request_data, tmp_path)
    report = json.loads((p / "run.json").read_text())
    assert not report["passed"] and not report["native_solver_executed"]
    deck = (p / "model.inp").read_text()
    assert "*STEP, NLGEOM, INC=100" in deck
    assert "*PLASTIC, HARDENING=ISOTROPIC" in deck
    assert "*DLOAD" not in deck
    assert "*STATIC,DIRECT" not in deck
    with pytest.raises(CaseError, match="completed checked"):
        read_nonlinear_run(p)


@pytest.mark.parametrize("kind", ["elastic", "plastic"])
def test_real_native_fixture_replay(kind):
    pytest.importorskip("pyccx")
    loaded = read_nonlinear_run(FIXTURES / kind)
    r = loaded["result"]
    assert r["passed"] and len(r["frames"]) == 2
    assert [f["load_factor"] for f in r["frames"]] == [0.5, 1]
    assert r["stress_measure"] == "Cauchy (true)"
    assert all(v < 5e-3 for v in r["checks"].values())
    assert r["iteration_history"]
    assert all(f["minimum_deformation_jacobian"] > 0 for f in r["frames"])
    assert (
        np.max(r["frames"][-1]["ip_equivalent_plastic_strain"]) > 0.001
        if kind == "plastic"
        else np.max(r["frames"][-1]["ip_equivalent_plastic_strain"]) == 0
    )
    if kind == "elastic":
        tip = loaded["case"].mesh.region_nodes("xmax")
        axial = np.mean(np.array(r["frames"][-1]["displacement_m"])[tip, 0])
        assert axial == pytest.approx(0.006, rel=1e-6)


def _reseal_file(p, name):
    report = json.loads((p / "run.json").read_text())
    report["files"][name] = hashlib.sha256((p / name).read_bytes()).hexdigest()
    (p / "run.json").write_text(json.dumps(report))


@pytest.mark.parametrize(
    "name",
    [
        "native/model.dat",
        "native/model.sta",
        "native/model.cvg",
        "native/model.inp",
        "result.json",
        "request.json",
    ],
)
def test_tamper_checks(tmp_path, name):
    pytest.importorskip("pyccx")
    p = tmp_path / "copy"
    shutil.copytree(FIXTURES / "plastic", p)
    with (p / name).open("a") as f:
        f.write("tamper")
    with pytest.raises(CaseError, match="checksum"):
        read_nonlinear_run(p)


def test_resealed_result_and_deck_do_not_bypass_replay(tmp_path):
    pytest.importorskip("pyccx")
    p = tmp_path / "copy"
    shutil.copytree(FIXTURES / "plastic", p)
    data = json.loads((p / "result.json").read_text())
    data["frames"][-1]["displacement_m"][4][0] += 0.1
    (p / "result.json").write_text(json.dumps(data))
    _reseal_file(p, "result.json")
    with pytest.raises(CaseError, match="do not reproduce"):
        read_nonlinear_run(p)
    (p / "native/model.inp").write_text("*STEP\n*STATIC\n*END STEP\n")
    _reseal_file(p, "native/model.inp")
    with pytest.raises(CaseError, match="request/deck"):
        read_nonlinear_run(p)


def test_partial_native_path_and_missing_fields_rejected(tmp_path, request_data):
    r = SolidNonlinearRequest.model_validate(request_data)
    p = tmp_path / "native"
    shutil.copytree(FIXTURES / "plastic/native", p)
    sta = (p / "model.sta").read_text()
    (p / "model.sta").write_text("\n".join(sta.splitlines()[:-1]) + "\n")
    with pytest.raises(SolveError, match="count mismatch"):
        nonlinear_result(r, p)
    (p / "model.sta").write_text(sta)
    data = (p / "model.dat").read_text()
    # Drop the last Gauss-point record while retaining the rest of the output.
    lines = data.splitlines()
    last = max(i for i, v in enumerate(lines) if v.strip() and v.strip()[0].isdigit())
    del lines[last]
    (p / "model.dat").write_text("\n".join(lines))
    with pytest.raises(SolveError, match="Incomplete"):
        nonlinear_result(r, p)


def test_native_cutback_diagnostics():
    r = convergence_history(
        "     1  1  1U  8  .0  .0  .1\n     1  1  2  3  .025  .025  .025\n"
    )
    assert not r[0]["converged"] and r[1]["converged"]
    assert r[1]["attempt"] == 2
    with pytest.raises(SolveError, match="STA"):
        convergence_history("1 1 garbage 3 .1 .1 .1")


def test_plastic_curve_cannot_be_silently_extrapolated(request_data):
    request_data["plastic_curve"][-1]["equivalent_plastic_strain"] = 0.0001
    r = SolidNonlinearRequest.model_validate(request_data)
    with pytest.raises(SolveError, match="extend the curve"):
        nonlinear_result(r, FIXTURES / "plastic/native")


def test_copy_csv_and_immutable_source(tmp_path):
    pytest.importorskip("pyccx")
    source = FIXTURES / "plastic"
    before = {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    }
    copy = copy_nonlinear_run(source, tmp_path)
    assert read_nonlinear_run(copy)["result"]["passed"]
    p = export_nonlinear_csv(copy, tmp_path)
    assert {f.name for f in p.iterdir()} == {
        "increments.csv",
        "nodes.csv",
        "integration_points.csv",
        "manifest.json",
    }
    import csv

    with (p / "increments.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [float(v["load_factor"]) for v in rows] == [0.5, 1]
    assert before == {
        p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()
    }
    with pytest.raises(CaseError, match="outside"):
        export_nonlinear_csv(copy, copy / "csv")


def test_vtu_keeps_increment_and_unaveraged_points(tmp_path):
    pv = pytest.importorskip("pyvista")
    pytest.importorskip("pyccx")
    source = FIXTURES / "plastic"
    p = export_nonlinear_vtu(source, tmp_path / "first.vtu", increment=1)
    g = pv.read(p)
    loaded = read_nonlinear_run(source)
    assert g.field_data["load_factor"][0] == 0.5
    assert g.cell_data["ip_von_mises_pa"].shape == (
        len(loaded["case"].mesh.tetrahedra),
        4,
    )
    assert g.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"].shape[1] == 24
    np.testing.assert_allclose(
        g.point_data["displacement_m"], loaded["result"]["frames"][0]["displacement_m"]
    )
    with pytest.raises(CaseError, match="accepted increment"):
        export_nonlinear_vtu(source, tmp_path / "bad.vtu", increment=3)


def test_headless_schema_and_no_graphics_import():
    code = "import anvil,sys; assert not any(x in sys.modules for x in ['gmsh','pyvista','PySide6','pyccx']); assert anvil.SolidNonlinearRequest"
    p = subprocess.run([sys.executable, "-c", code], text=True, capture_output=True)
    assert p.returncode == 0, p.stderr
    p = subprocess.run(
        [sys.executable, "-m", "anvil", "schema", "solid-nonlinear"],
        text=True,
        capture_output=True,
    )
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["properties"]["kind"]["const"] == "solid_nonlinear"
