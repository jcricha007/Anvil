"""Request contracts, real native-format replay, tamper checks and exports."""

import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
import numpy as np
import pytest
from anvil.solid_eigen import (
    SolidEigenRequest,
    render_eigen_deck,
    solve_eigen,
    export_eigen_input,
)
from anvil.eigen_archives import (
    read_eigen_run,
    copy_eigen_run,
    export_eigen_csv,
    export_eigen_vtu,
    eigen_grid,
)
from anvil.models import CaseError, SolveError

FIXTURES = Path(__file__).parent / "fixtures/eigen_native"


@pytest.fixture
def eigen_request():
    return SolidEigenRequest.model_validate_json(
        (FIXTURES / "modal/request.json").read_text()
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("modes", 0),
        ("modes", 21),
        ("modes", True),
        ("modes", 2.5),
        ("density_kg_m3", None),
        ("density_kg_m3", 0),
        ("density_kg_m3", float("inf")),
        ("density_kg_m3", float("nan")),
        ("analysis", "harmonic"),
        ("timeout_s", 0),
        ("timeout_s", 3601),
        ("kind", "solid3d"),
        ("schema_version", "2.0"),
        ("unknown", 1),
    ],
)
def test_eigen_contract_invalid(eigen_request, key, value):
    data = eigen_request.model_dump()
    data[key] = value
    with pytest.raises(ValueError):
        SolidEigenRequest.model_validate(data)


def test_load_and_support_scope(eigen_request):
    from anvil.solids import SolidForce

    eigen_request.case.forces.append(SolidForce(node=4, force_n=(1, 0, 0)))
    with pytest.raises(ValueError, match="clearing loads"):
        render_eigen_deck(eigen_request)
    data = json.loads((FIXTURES / "buckling/request.json").read_text())
    data["case"]["surface_loads"] = []
    with pytest.raises(ValueError, match="nonzero reference"):
        SolidEigenRequest.model_validate(data)
    data["case"]["surface_loads"] = [dict(region="xmax", pressure_pa=10)]
    with pytest.raises(ValueError, match="pressure/follower"):
        SolidEigenRequest.model_validate(data)
    data["case"]["supports"] = [dict(node=0, dofs=[1])]
    with pytest.raises(ValueError, match="rigid-body"):
        SolidEigenRequest.model_validate(data)


def test_nested_mutation_revalidated_before_archive(eigen_request, tmp_path):
    eigen_request.case.material.__dict__["young_modulus_pa"] = -1
    with pytest.raises(ValueError):
        solve_eigen(eigen_request, tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("kind", ["modal", "buckling"])
def test_native_fixture_replay(kind):
    pytest.importorskip("pyccx")
    loaded = read_eigen_run(FIXTURES / kind)
    assert loaded["result"]["passed"]
    for m in loaded["result"]["modes"]:
        assert np.linalg.norm(m["shape_unit_peak"], axis=1).max() == pytest.approx(1.0)
        assert m["backward_error"] < 2e-6
        assert m["rayleigh_value"] == pytest.approx(m["eigenvalue"], rel=2e-4)
        assert (m["frequency_hz"] is not None) == (kind == "modal")
    if kind == "modal":
        assert loaded["result"]["mass_kg"] == pytest.approx(0.06 * 0.03 * 0.02 * 2700)
    else:
        assert (
            loaded["report"]["preload_directory"] + "/run.json"
            in loaded["report"]["files"]
        )


@pytest.mark.parametrize("kind", ["modal", "buckling"])
@pytest.mark.parametrize("matrix", [True, False])
def test_native_procedures_are_not_static(kind, matrix):
    pytest.importorskip("pyccx")
    r = SolidEigenRequest.model_validate_json(
        (FIXTURES / kind / "request.json").read_text()
    )
    s = render_eigen_deck(r, matrices=matrix)
    assert ("*FREQUENCY" if kind == "modal" else "*BUCKLE") in s
    assert ("SOLVER=MATRIXSTORAGE" in s) == matrix
    assert "*STATIC" not in s
    assert ("*DENSITY" in s) == (kind == "modal")
    assert ("*CLOAD" in s) == (kind == "buckling")


@pytest.mark.parametrize("kind", ["modal", "buckling"])
def test_copy_and_csv_bind_normalized_fields(tmp_path, kind):
    pytest.importorskip("pyccx")
    source = FIXTURES / kind
    before = (source / "run.json").read_bytes()
    copy = copy_eigen_run(source, tmp_path / "copies")
    loaded = read_eigen_run(copy)
    dest = export_eigen_csv(copy, tmp_path / "csv")
    with (dest / "shapes.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == loaded["request"].modes * len(loaded["case"].mesh.nodes)
    np.testing.assert_allclose(
        [float(rows[4][k]) for k in ["normalized_x", "normalized_y", "normalized_z"]],
        loaded["result"]["modes"][0]["shape_unit_peak"][4],
    )
    assert "dimensionless" in (dest / "manifest.json").read_text()
    with pytest.raises(CaseError):
        copy_eigen_run(copy, copy / "bad")
    with pytest.raises(CaseError):
        export_eigen_csv(copy, copy)
    assert (source / "run.json").read_bytes() == before


@pytest.mark.parametrize(
    "tamper",
    [
        "checksum",
        "matrix",
        "dofs",
        "shape_header",
        "eigenvalue",
        "deck",
        "stored",
        "preload",
    ],
)
def test_tamper_even_when_resealed(tmp_path, tamper):
    pytest.importorskip("pyccx")
    target = tmp_path / "run"
    shutil.copytree(FIXTURES / ("buckling" if tamper == "preload" else "modal"), target)
    report = json.loads((target / "run.json").read_text())
    if tamper in ["checksum", "stored"]:
        name = "result.json"
        data = json.loads((target / name).read_text())
        data["modes"][0]["eigenvalue"] *= 1.1
        (target / name).write_text(json.dumps(data))
    elif tamper == "matrix":
        name = "matrices/model.sti"
        s = (target / name).read_text()
        lines = s.splitlines()
        parts = lines[0].split()
        parts[-1] = str(float(parts[-1]) * 1.1)
        lines[0] = " ".join(parts)
        (target / name).write_text("\n".join(lines) + "\n")
    elif tamper == "dofs":
        name = "matrices/model.dof"
        s = (target / name).read_text()
        lines = s.splitlines()
        lines[1] = lines[0]
        (target / name).write_text("\n".join(lines) + "\n")
    elif tamper == "shape_header":
        name = "native/model.dat"
        s = (
            (target / name)
            .read_text()
            .replace("N U M B E R     1", "N U M B E R     2")
        )
        (target / name).write_text(s)
    elif tamper == "eigenvalue":
        name = "native/model.dat"
        s = (target / name).read_text()
        lines = s.splitlines()
        i = next(
            i
            for i, line in enumerate(lines)
            if len(line.split()) == 5 and line.split()[0] == "1"
        )
        parts = lines[i].split()
        parts[1] = str(float(parts[1]) * 1.1)
        lines[i] = " ".join(parts)
        (target / name).write_text("\n".join(lines) + "\n")
    elif tamper == "deck":
        name = "native/model.inp"
        (target / name).write_text(
            (target / name).read_text().replace("*FREQUENCY", "*STATIC")
        )
    else:
        name = report["preload_directory"] + "/run.json"
        d = json.loads((target / name).read_text())
        d["passed"] = False
        (target / name).write_text(json.dumps(d))
    if tamper != "checksum":
        report["files"][name] = hashlib.sha256((target / name).read_bytes()).hexdigest()
        (target / "run.json").write_text(json.dumps(report))
    with pytest.raises((CaseError, SolveError, ValueError)):
        read_eigen_run(target)


def test_export_only_and_cli_schema(eigen_request, tmp_path, capsys):
    from anvil.cli import main

    assert main(["schema", "solid-eigen"]) == 0
    assert json.loads(capsys.readouterr().out)["properties"]["analysis"]["enum"] == [
        "modal",
        "buckling",
    ]
    pytest.importorskip("pyccx")
    p = export_eigen_input(eigen_request, tmp_path)
    assert json.loads((p / "run.json").read_text())["status"] == "export_only"
    with pytest.raises(CaseError):
        read_eigen_run(p)
    assert main(["inspect-eigen-run", str(FIXTURES / "modal")]) == 0
    assert (
        main(
            [
                "export-eigen-csv",
                str(FIXTURES / "modal"),
                "--output",
                str(tmp_path / "csv"),
            ]
        )
        == 0
    )


def test_cancel_native_child_preserves_diagnostics(tmp_path):
    from anvil.mystran_native import _execute

    event = threading.Event()
    timer = threading.Timer(0.15, event.set)
    try:
        with pytest.raises(SolveError, match="cancel"):
            _execute(
                [
                    sys.executable,
                    "-c",
                    'import time;print("started",flush=True);time.sleep(30)',
                ],
                tmp_path,
                5,
                "solve",
                cancel_event=event,
                on_start=timer.start,
            )
    finally:
        timer.cancel()
    assert (tmp_path / "solve.stdout.log").exists()


@pytest.mark.parametrize("limit", ["MAX_FILE_BYTES", "MAX_WORK_BYTES"])
def test_completed_stages_cannot_publish_an_oversized_archive(
    eigen_request, tmp_path, monkeypatch, limit
):
    pytest.importorskip("pyccx")
    from anvil import solid_eigen, eigen_results
    from anvil.mystran_native import NativeCheckError

    def execute(argv, cwd, timeout_s, label, **options):
        if options.get("on_start"):
            options["on_start"]()
        (cwd / (label + ".stdout.log")).write_text(
            "Version 2.23\nJob finished\n", encoding="ascii"
        )

    monkeypatch.setattr(solid_eigen, "_execute", execute)
    monkeypatch.setattr(solid_eigen, limit, 1)
    monkeypatch.setattr(
        eigen_results, "eigen_result", lambda *args: dict(passed=True, checks={})
    )
    with pytest.raises(NativeCheckError, match="size budget") as exc:
        solve_eigen(eigen_request, tmp_path, executable=sys.executable)
    report = json.loads((exc.value.directory / "run.json").read_text())
    assert report["native_solver_completed"] and not report["passed"]
    assert report["status"] == "failed"
    with pytest.raises(CaseError):
        read_eigen_run(exc.value.directory)


@pytest.mark.parametrize("kind", ["modal", "buckling"])
def test_mode_grid_vtu_and_offscreen_view(tmp_path, kind):
    if os.environ.get("ANVIL_VIEWER_TEST") != "1":
        pytest.skip("Set ANVIL_VIEWER_TEST=1 for native offscreen VTK")
    pv = pytest.importorskip("pyvista")
    pytest.importorskip("pyccx")
    loaded = read_eigen_run(FIXTURES / kind)
    grid = eigen_grid(loaded, 2)
    assert "displacement_m" not in grid.point_data
    np.testing.assert_allclose(
        grid["normalized_mode_vector"], loaded["result"]["modes"][1]["shape_unit_peak"]
    )
    p = export_eigen_vtu(FIXTURES / kind, tmp_path / "mode.vtu", mode=2)
    np.testing.assert_allclose(
        pv.read(p)["normalized_mode_vector"], grid["normalized_mode_vector"]
    )
    with pytest.raises(CaseError):
        export_eigen_vtu(FIXTURES / kind, p)
    assert grid.clip(normal="x").n_cells > 0 and grid.slice(normal="x").n_cells > 0
    from anvil.solid_scene import surface_grid

    surface = surface_grid(loaded["case"].mesh)
    v = np.asarray(loaded["result"]["modes"][1]["shape_unit_peak"])
    surface["normalized_mode_magnitude"] = np.linalg.norm(v, axis=1)
    plotter = pv.Plotter(off_screen=True, window_size=(500, 400))
    try:
        plotter.add_mesh(surface, scalars="normalized_mode_magnitude")
        plotter.show(auto_close=False)
        surface.points = np.asarray(loaded["case"].mesh.nodes) + 0.005 * v
        plotter.render()
        plotter.screenshot(tmp_path / "mode.png")
        assert (tmp_path / "mode.png").stat().st_size > 2000
    finally:
        plotter.close()
