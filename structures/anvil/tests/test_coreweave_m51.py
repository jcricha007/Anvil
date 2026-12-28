import pytest
from anvil.coreweave_analysis import save
from anvil.coreweave_verification import specimen
from oxcart_coreweave.comparison import revision, worker
from oxcart_coreweave.geometry_project import decode_project
from oxcart_coreweave.panel_study import build
from oxcart_coreweave.ply_regions import plan, save_new
from oxcart_coreweave.transitions import screen


def test_search(tmp_path):
    raw = specimen()
    request = build(decode_project(raw), ["A", "B"], "pull", "4 2", "", "6000 0 0", "0")
    folder, path = tmp_path/"run", tmp_path/"limits.cwcheck"
    save(raw, request, folder)
    limits = dict(max_drops=0, max_cluster=1, min_common_pct=100, cover=1,
                  min_spacing_mm=5, max_step_mm=.25, max_turn_deg=90, max_run=8)
    save_new(path, screen(raw, plan(raw), limits))
    params = dict(folder=folder, review=path, min_stiffness_n_mm=1,
                  options={z: [[0]*4, [0]*6] for z in ("A", "B")})
    response = worker(raw, "optimize", max_mass_g=60, **params)
    assert response["evaluated"] == 4 and response["feasible"] == 2
    assert [r["mass_g"] for r in response["rows"]] == pytest.approx([32, 48])
    assert response["rows"][1]["stiffness_n_mm"] == pytest.approx(90000, rel=.02)
    assert len(decode_project(revision(raw, response["rows"][1]["stacks"])).identities["A"]["plies"]) == 6
    with pytest.raises(ValueError, match="No feasible"):
        worker(raw, "optimize", max_mass_g=1, **params)
