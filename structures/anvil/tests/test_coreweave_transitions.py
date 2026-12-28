import pytest

from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.ply_regions import plan, save_new
from oxcart_coreweave.transitions import distance, screen, read_check


LIMITS = dict(max_drops=1, max_cluster=1, min_common_pct=75, cover=1,
              min_spacing_mm=5, max_step_mm=.25, max_turn_deg=45, max_run=4)


def test_drop_controls_and_revision(tmp_path):
    p = decode_project(specimen())
    p.layups["B"]["plies"].pop(1)
    p.identities["B"]["plies"].pop(1)
    raw = encode_project(p)
    approved = plan(raw, [[[1, 1], [3, 2], [4, 3]]])
    report = screen(raw, approved, LIMITS)
    assert report["findings"] == []
    assert report["transitions"][0]["terminated"] == {"A": [2], "B": []}
    path = tmp_path/"result.cwcheck"
    save_new(path, report)
    assert read_check(raw, path) == report
    with pytest.raises(ValueError):
        read_check(specimen(), path)
    for key, value in (("cover", 2), ("max_drops", 0), ("max_cluster", 0),
                       ("max_step_mm", .2), ("min_common_pct", 80), ("max_run", 3)):
        assert screen(raw, approved, dict(LIMITS, **{key: value}))["findings"]
    with pytest.raises(ValueError):
        screen(raw, approved, dict(LIMITS, max_step_mm=float("nan")))


def test_spacing_and_orientation():
    a = [(0, 0, 0), (10, 0, 0)]
    assert distance(a, [(2, -1, 5), (2, 1, 5)]) == pytest.approx(5)
    assert distance(a, [(2, 0, 0), (2, 1, 0)]) == pytest.approx(0)
    assert distance(a, [(2, 4, 0), (5, 4, 0)]) == pytest.approx(4)
    project = decode_project(specimen())
    project.layups["B"]["plies"][1]["angle_deg"] = 90
    raw = encode_project(project)
    assert any("turn" in v for v in screen(raw, plan(raw), LIMITS)["findings"])
