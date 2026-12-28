import pytest
from anvil.coreweave_analysis import save
from anvil.coreweave_verification import specimen, request
from oxcart_coreweave.comparison import worker, revision, baseline
from oxcart_coreweave.geometry_project import decode_project, encode_project, initial_ids
from oxcart_coreweave.ply_regions import plan, save_new
from oxcart_coreweave.transitions import screen


def example(tmp_path):
    p = decode_project(specimen())
    for layer in p.layups.values():
        layer["plies"] = [dict(ply, thickness_mm=.125) for ply in layer["plies"]*2]
    p.identities = initial_ids(p.preview, p.zones, p.layups)
    raw = encode_project(p)
    folder = tmp_path/"run"
    save(raw, request(0), folder)
    limits = dict(max_drops=1, max_cluster=1, min_common_pct=75, cover=1,
                  min_spacing_mm=5, max_step_mm=.25, max_turn_deg=45, max_run=8)
    path = tmp_path/"check.cwcheck"
    save_new(path, screen(raw, plan(raw), limits))
    return raw, folder, path


def test_comparison(tmp_path):
    raw, folder, review = example(tmp_path)
    result = worker(raw, "compare", folder=folder, review=review, name="A",
                    cases=[dict(id="x", stress_mpa=[30, -5, 3])], source="Test")
    base, local, both = result["rows"]
    assert base["common"] == both["common"] == 8
    assert local["common"] < 8 and local["findings"]
    assert base["mass_g"] == pytest.approx(both["mass_g"])
    assert revision(raw, both["stacks"]) != raw
    with pytest.raises(ValueError, match="differ"):
        baseline(specimen(), folder, review)
