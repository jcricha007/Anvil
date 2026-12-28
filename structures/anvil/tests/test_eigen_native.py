"""Opt-in real CalculiX qualification, independent of desktop display."""

import os
from pathlib import Path
import numpy as np
import pytest
from anvil.solid_eigen import SolidEigenRequest, solve_eigen
from anvil.eigen_archives import read_eigen_run

pytestmark = pytest.mark.skipif(
    not os.environ.get("ANVIL_CALCULIX_EXECUTABLE"),
    reason="Set ANVIL_CALCULIX_EXECUTABLE for real native eigenanalysis",
)


def test_native_analytical_refinement_scaling(tmp_path):
    if os.environ.get("ANVIL_GMSH_TEST") != "1":
        pytest.skip("Set ANVIL_GMSH_TEST=1 for refinement benchmark")
    from anvil.eigen_acceptance import eigen_acceptance

    folder, report = eigen_acceptance(tmp_path, require_native=True)
    assert report["passed"], report
    assert len(report["levels"]) == 3


@pytest.mark.parametrize("kind", ["modal", "buckling"])
def test_deep_archives_short_native_execution(tmp_path, monkeypatch, kind):
    from anvil import solid_eigen

    original = solid_eigen.native_workspace
    monkeypatch.setattr(
        solid_eigen,
        "native_workspace",
        lambda archive, report: original(archive, report, short_path=True),
    )
    r = SolidEigenRequest.model_validate_json(
        (
            Path(__file__).parent / "fixtures/eigen_native" / kind / "request.json"
        ).read_text()
    )
    root = tmp_path / ("deep-study-" * 12) / ("another-level-" * 8)
    p = solve_eigen(r, root)
    loaded = read_eigen_run(p)
    assert loaded["result"]["passed"]
    for stage in ["native", "matrices"]:
        info = loaded["report"][stage + "_execution"]
        assert info["native_work_policy"] == "isolated_short_path"
        assert not Path(info["native_work_directory"]).exists()


def test_negative_spectrum_is_checked_before_review(tmp_path):
    import json
    from anvil.mystran_native import NativeCheckError
    from anvil.solids import SolidSurfaceLoad

    r = SolidEigenRequest.model_validate_json(
        (
            Path(__file__).parent / "fixtures/eigen_native/buckling/request.json"
        ).read_text()
    )
    r.case.surface_loads = [SolidSurfaceLoad(region="xmax", total_force_n=(1000, 0, 0))]
    try:
        p = solve_eigen(r, tmp_path)
    except NativeCheckError as exc:
        # ARPACK can return a poorly converged reversed-load spectrum. Never
        # expose it as checked merely because the native job exited normally.
        result = json.loads((exc.directory / "result.json").read_text())
        assert not result["passed"]
        assert (
            result["checks"]["backward_error"] > 2e-6
            or result["checks"]["rayleigh_relative"] > 2e-4
        )
        assert all(m["buckling_factor"] < 0 for m in result["modes"])
        with pytest.raises(ValueError):
            read_eigen_run(exc.directory)
        return
    loaded = read_eigen_run(p)
    assert all(m["buckling_factor"] < 0 for m in loaded["result"]["modes"])


def test_small_si_parts_retain_extremal_face_names(tmp_path):
    if os.environ.get("ANVIL_GMSH_TEST") != "1":
        pytest.skip("Set ANVIL_GMSH_TEST=1")
    from anvil.solids import SolidGeometry, SolidMesh
    from anvil.solid_meshing import mesh_solid

    p = mesh_solid(
        SolidGeometry(length_m=0.006, width_m=0.003, height_m=0.002, mesh_size_m=0.004),
        tmp_path,
    )
    mesh = SolidMesh.model_validate_json((p / "mesh.json").read_text())
    assert {"xmin", "xmax", "ymin", "ymax", "zmin", "zmax"} <= mesh.face_regions.keys()
