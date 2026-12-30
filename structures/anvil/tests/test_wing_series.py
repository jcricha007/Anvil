"""Compare pinned sites even when the most stressed member changes."""
import os

import pytest

pytest.importorskip("scipy")
pytest.importorskip("gmsh")
from anvil.wing_series import classify, series


def test_moving_peak_and_source_change():
    row = dict(region_cells=30, volume_m3=1., median_edge_mm=2., peak_pa=2.,
               rms_pa=1.5, point_displacement_m=[0., 0., 1.], min_mean_ratio=.45,
               p95_pa=1.8, peak_centre_mm=[0., 0., 0.], wall_resolved=True)
    levels = [dict(case="shear", order="C3D4", physical_sha256="same", materials={}, root_springs={}, probes_mm={},
                   mesh_sha256=str(i), sites={s: dict(row, median_edge_mm=2./i, region_cells=i*30)
                                             for s in ("adhesive", "seat")}) for i in (1, 2, 3)]
    assert classify(levels)["seat"]["local_status"] == "stable"
    levels[-1]["sites"]["seat"]["peak_centre_mm"] = [0., 1.5, 0.]
    status = classify(levels)
    assert status["seat"]["local_status"] == "review"
    assert status["adhesive"]["local_status"] == "stable"
    levels[1]["case"] = "couple"
    with pytest.raises(ValueError, match="physical reference"):
        classify(levels)


@pytest.mark.skipif(os.environ.get("ANVIL_GMSH_TEST") != "1", reason="Run the installed refinement series")
def test_three_levels_and_connections(tmp_path):
    ccx = os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
    result = series(tmp_path/"run", "couple", ccx=ccx)
    for order, run in result["orders"].items():
        assert set(run["diagnostics"]) == {"adhesive", "seat"}
        if ccx:
            assert run["levels"][0]["crosscheck"]["within_tolerance"]
        assert len(run["levels"]) == 3
        assert all(r["sites"]["seat"]["wall"]["wall_path_mm"] == pytest.approx(2.) for r in run["levels"])
        for status in run["diagnostics"].values():
            assert len(status["changes"]) == 2
            assert bool(status["warnings"]) == (status["local_status"] == "review")
    trials = result["connections"]["trials"]
    assert result["wall_only"]["sites"]["seat"]["wall"]["cells"] > 6
    assert trials["sampling"]["root_springs"]["Skin|Root"] == pytest.approx(16.e6)
    assert trials["footprint"]["root_springs"]["Skin|Root"] == pytest.approx(12.e6)
    assert len({row["mesh_sha256"] for row in trials.values()}) == 1
    assert trials["support"]["energy_j"] > result["orders"]["C3D4"]["levels"][1]["energy_j"]
