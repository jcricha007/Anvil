import pytest

from anvil.fitted_strength import foundry_limit, report
from anvil.fitted_case import digest
from anvil.fitted_adaptive import diagnose
from test_fitted_strength import review, compact, levels


def test_sizing_hold_and_material_revision():
    r = review()
    prop = dict(unit="Pa", value=300.e6, basis="design_allowable", conditions="dry")
    e = dict(ref=dict(id="a",revision=1),document=dict(properties=dict(yield_strength=prop)))
    r["card_evidence"] = {"wing":e}
    limit = foundry_limit(e)
    assert limit.yield_mpa == 300. and limit.card_sha256 == digest(e)
    cfg = {"allowables":{"wing":limit}}
    trends = compact(levels())
    trends[0]["members"]["wing"]["peak_von_mises_pa"] = 60.e6
    item = report(r,cfg,trends)["members"]["wing"]
    assert item["margin"] == pytest.approx(2.)
    assert item["sizing"] == "Sizing on hold" and "Unresolved mesh" in item["holds"]
    e["ref"]["revision"] = 2
    with pytest.raises(ValueError,match="revision"):
        report(r,cfg)
    prop["basis"] = "typical"
    with pytest.raises(ValueError,match="design allowable"):
        foundry_limit(e)


def test_near_zero_uses_explicit_units():
    rows = [dict(region_cells=30*n, volume_m3=1.e-6, median_edge_mm=1./n,
                 rms_pa=10., peak_pa=10., point_displacement_m=[0.,0.,0.],
                 min_mean_ratio=.45, p95_pa=10.,peak_centre_mm=[0.,0.,0.]) for n in (1,2,3)]
    assert diagnose(rows,.05)["local_status"] == "stable"
    rows[-1]["point_displacement_m"][0] = 1.e-7
    assert diagnose(rows,.05)["local_status"] == "review"
