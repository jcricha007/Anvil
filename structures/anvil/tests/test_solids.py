"""Analytical checks and real-output format fixtures; these do not certify a runtime."""

import copy, json, hashlib, subprocess, sys
from pathlib import Path
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.solids import (
    SolidMesh,
    SolidCase,
    SolidGeometry,
    SolidSurfaceLoad,
    EDGES,
    GAUSS,
    shape,
    gradients,
    strain_vector,
    stress_invariants,
    applied_forces,
    surface_quadrature,
)
from anvil.calculix import read_native_solid, render_solid_deck
from anvil.solid_results import solid_result
from anvil.solid_archives import read_solid_run, copy_solid_run, export_solid_csv
from anvil.models import CaseError, SolveError
from anvil.engineering_runs import seal_run
from anvil.io import case_digest

FIXTURE = Path(__file__).parent / "fixtures/solid_native"


@pytest.fixture
def case():
    return SolidCase.model_validate_json(
        (FIXTURE / "request.json").read_text(encoding="utf-8")
    )


def test_quadratic_shape_partition_and_affine_strain(case):
    x = np.asarray(case.mesh.nodes)
    h = np.array([[0.01, 0.003, 0.005], [0.002, -0.001, 0.006], [0.007, 0.004, 0.002]])
    u = x @ h.T + np.array([3.0, 2.0, 1.0])
    for l in GAUSS:
        n, d = shape(l)
        assert n.sum() == pytest.approx(1)
        np.testing.assert_allclose(d.sum(axis=0), 0, atol=1e-15)
        _, g, j = gradients(x, l)
        assert j == pytest.approx(1)
        np.testing.assert_allclose(
            strain_vector(u, g), [0.01, -0.001, 0.002, 0.005, 0.01, 0.012], atol=2e-15
        )


def test_correct_three_dimensional_von_mises_and_principal():
    vm, p = stress_invariants(
        [[100.0, 0, 0, 0, 0, 0], [1, 1, 1, 0, 0, 0], [0, 0, 0, 10, 0, 0]]
    )
    np.testing.assert_allclose(vm, [100, 0, np.sqrt(3) * 10])
    np.testing.assert_allclose(p[0], [100, 0, 0])
    np.testing.assert_allclose(p[2], [10, 0, -10])


def test_quadratic_consistent_surface_force_and_pressure_moment(case):
    c = case.model_copy(deep=True)
    c.forces = []
    c.surface_loads = [SolidSurfaceLoad(region="face_1", pressure_pa=120.0)]
    loads = applied_forces(c)
    np.testing.assert_allclose(loads.sum(axis=0), [0, 0, 60], atol=1e-12)
    np.testing.assert_allclose(
        np.cross(c.mesh.nodes, loads).sum(axis=0), [20, -20, 0], atol=1e-12
    )
    # A constant traction on a quadratic triangle loads its edge nodes, not equal nodal shares.
    np.testing.assert_allclose(loads[:4], 0, atol=1e-12)
    assert loads[4, 2] == pytest.approx(20.0)


@pytest.mark.parametrize(
    "mutation",
    [
        "inverted",
        "last_edges",
        "unused",
        "duplicate",
        "internal_face",
        "rigid",
        "nearly_incompressible",
    ],
)
def test_invalid_mesh_and_supports(case, mutation):
    data = case.model_dump()
    if mutation == "inverted":
        data["mesh"]["tetrahedra"][0] = [1, 0, 2, 3, 4, 6, 5, 8, 7, 9]
    elif mutation == "last_edges":
        data["mesh"]["tetrahedra"][0] = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]
    elif mutation == "unused":
        data["mesh"]["nodes"].append([2, 2, 2])
    elif mutation == "duplicate":
        data["mesh"]["tetrahedra"] *= 2
    elif mutation == "internal_face":
        data["mesh"]["face_regions"]["bad"] = [(0, 5)]
    elif mutation == "rigid":
        data["supports"] = data["supports"][:1]
    else:
        data["material"]["poisson_ratio"] = 0.499
    with pytest.raises(ValidationError):
        SolidCase.model_validate(data)


def native_fields(case):
    pytest.importorskip("pyccx")
    return read_native_solid(case, FIXTURE / "native")


def test_native_format_fixture_and_triaxial_reference(case):
    raw = native_fields(case)
    r = solid_result(case, raw)
    assert r["passed"], r["checks"]
    np.testing.assert_allclose(
        raw["ip_stress_pa"],
        np.tile([1e5, -2e4, 3e4, 12000.0, 5000.0, -8000.0], (1, 4, 1)),
        atol=1e-6,
    )
    np.testing.assert_allclose(
        np.asarray(raw["displacement_m"])[1], [1.385714e-6, 0, 0], atol=1e-12
    )
    assert (
        render_solid_deck(case).encode("ascii")
        == (FIXTURE / "native/model.inp").read_bytes()
    )


@pytest.mark.parametrize(
    "field",
    [
        "ip_stress_pa",
        "ip_strain_tensor",
        "displacement_m",
        "native_force_n",
        "ip_energy_density_j_m3",
    ],
)
def test_physical_checks_reject_corrupted_native_fields(case, field):
    raw = native_fields(case)
    values = np.asarray(raw[field])
    values.flat[0] += max(float(np.abs(values).max()), 1e-6) * 0.1
    raw[field] = values.tolist()
    assert not solid_result(case, raw)["passed"]


def archive(tmp_path, case):
    import shutil
    from anvil.calculix import CCX_VERSION, PYCCX_VERSION, CHECK_TOLERANCE

    root = tmp_path / "solid"
    shutil.copytree(FIXTURE, root)
    raw = native_fields(case)
    result = solid_result(case, raw)
    for name, value in [("native-results.json", raw), ("result.json", result)]:
        (root / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    report = {
        "schema_version": "1.0",
        "kind": "solid_run",
        "backend": "calculix",
        "backend_version": CCX_VERSION,
        "pyccx_version": PYCCX_VERSION,
        "tolerance_relative": CHECK_TOLERANCE,
        "status": "physical_checks_passed",
        "passed": True,
        "native_solver_executed": True,
        "native_solver_completed": True,
        "executable_sha256": "0" * 64,
        "request_sha256": case_digest(case),
        "checks": result["checks"],
    }
    seal_run(root, report)
    return root


def test_portable_reopen_copy_csv_without_executable(tmp_path, case, monkeypatch):
    root = archive(tmp_path, case)
    monkeypatch.delenv("ANVIL_CALCULIX_EXECUTABLE", raising=False)
    assert read_solid_run(root)["result"]["passed"]
    dest = copy_solid_run(root, tmp_path / "copy")
    assert read_solid_run(dest)["result"]["passed"]
    output = export_solid_csv(root, tmp_path / "csv")
    assert (
        "integration_point_one_based" in (output / "integration-points.csv").read_text()
    )
    with pytest.raises(CaseError):
        copy_solid_run(root, root / "nested")
    with pytest.raises(CaseError):
        export_solid_csv(root, root)


@pytest.mark.parametrize(
    "mutation",
    [
        "payload",
        "resealed_result",
        "traversal",
        "missing_native",
        "weaken_tolerance",
        "truncated_frd",
    ],
)
def test_archive_tampering_rejected(tmp_path, case, mutation):
    root = archive(tmp_path, case)
    report = json.loads((root / "run.json").read_text())
    if mutation == "payload":
        (root / "result.json").write_text("{}")
    elif mutation == "resealed_result":
        result = json.loads((root / "result.json").read_text())
        result["ip_von_mises_pa"][0][0] *= 2
        (root / "result.json").write_text(json.dumps(result))
        report["files"]["result.json"] = hashlib.sha256(
            (root / "result.json").read_bytes()
        ).hexdigest()
    elif mutation == "traversal":
        report["files"]["../outside"] = "0" * 64
    elif mutation == "missing_native":
        del report["files"]["native/model.dat"]
    elif mutation == "weaken_tolerance":
        report["tolerance_relative"] = 1.0
    else:
        p = root / "native/model.frd"
        p.write_text(p.read_text()[:-100])
        report["files"]["native/model.frd"] = hashlib.sha256(p.read_bytes()).hexdigest()
    (root / "run.json").write_text(json.dumps(report))
    with pytest.raises((CaseError, SolveError)):
        read_solid_run(root)


def test_core_import_does_not_load_optional_3d_packages():
    code = 'import anvil,sys; assert not any(k in sys.modules for k in ["pyccx","gmsh","pyvista","vtk","tkinter","matplotlib","scipy"])'
    subprocess.run([sys.executable, "-c", code], check=True)


def test_native_runner_probe_exit_does_not_weaken_solve(tmp_path):
    from anvil.mystran_native import _execute

    _execute(
        [sys.executable, "-c", "raise SystemExit(201)"],
        tmp_path,
        5,
        "probe",
        solver_name="CalculiX",
        allowed_exit_codes=(0, 201),
    )
    with pytest.raises(SolveError, match="status 201"):
        _execute(
            [sys.executable, "-c", "raise SystemExit(201)"],
            tmp_path,
            5,
            "solve",
            solver_name="CalculiX",
        )


def test_solid_cli_schema_and_missing_native(case, tmp_path, capsys, monkeypatch):
    from anvil.cli import main

    assert main(["schema", "solid"]) == 0
    assert (
        json.loads(capsys.readouterr().out)["properties"]["kind"]["const"] == "solid3d"
    )
    monkeypatch.delenv("ANVIL_CALCULIX_EXECUTABLE", raising=False)
    assert (
        main(["acceptance-solids", "--require-native", "--output", str(tmp_path)]) == 1
    )
    assert json.loads(capsys.readouterr().out)["full_native_acceptance"] is False
