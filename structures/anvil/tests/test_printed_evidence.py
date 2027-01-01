import pytest
from anvil.printed_evidence import Part, build_digest, compare, digest


def sample():
    rows, parts = {}, {}
    for i in (1,2):
        name = str(i)
        rows[name] = dict(mass_kg=i/1000, cg_m=[.01*i, 0, 0], sha256=name*64,
                          profile=dict(walls=2), mode="Parametric CAD")
        parts[name] = dict(specimen=name, mass_g=i, cg_mm=[i*10,0,0], uncertainty_g=.001,
                           uncertainty_mm=.1, printer="P1S", material="PLA", foundry_revision="2",
                           foundry_sha256="a"*64, orientation_deg=[0,0,0], step_sha256=name*64,
                           profile_sha256=digest(rows[name]["profile"]))
    return rows,dict(format="anvil-printed-evidence-1", provenance="manufactured", source="scale",
                     job_sha256="e"*64, parts=parts, mass_limit_pct=2., cg_limit_mm=.5,
                     coupon_limit_pct=5., assembly=dict(specimen="KIT", mass_g=3, cg_mm=[16.7,0,0],
                                                       uncertainty_g=.01, uncertainty_mm=.1))


def test_balance():
    rows, obs = sample()
    result = compare(rows,obs,"e"*64)
    assert result["assembly"]["cg_mm"][0] == pytest.approx(50/3)
    assert result["within_bounds"] and result["sizing_on_hold"] and not result["coupons_complete"]
    obs["parts"]["1"]["uncertainty_g"] = .03
    assert not compare(rows,obs,"e"*64)["within_bounds"]
    obs["assembly"]["cg_mm"][2] = .41
    assert not compare(rows,obs,"e"*64)["assembly"]["within_bounds"]


@pytest.mark.parametrize("field",["selection","job","profile","part","specimen"])
def test_wrong_selection(field):
    rows,obs = sample()
    if field=="selection": rows.pop("2")
    if field=="job": obs["job_sha256"]="b"*64
    if field=="profile": rows["1"]["profile"]["walls"]=4
    if field=="part": rows["2"]["sha256"]="a"*64
    if field=="specimen": obs["assembly"]["specimen"]="1"
    with pytest.raises(ValueError):
        compare(rows,obs,"e"*64)


def test_coupon_axes():
    rows,obs = sample()
    part = obs["parts"]["1"]
    card = dict(step_sha256="1"*64,young_mpa=[2000,1500,750],tension_mpa=[64,44,22])
    part["coupons"] = dict(build_sha256=build_digest("e"*64,Part(**part)), source="bench",
                           specimens=["x","y","z"], young_mpa=[2000,1500,750], tension_mpa=[64,44,22],
                           uncertainty_pct=1,card_sha256=digest(card))
    assert compare(rows,obs,"e"*64,{"1":card})["within_bounds"]
    part["coupons"]["tension_mpa"][2]=20
    assert not compare(rows,obs,"e"*64,{"1":card})["within_bounds"]
    part["foundry_revision"]="3"
    with pytest.raises(ValueError,match="build"):
        compare(rows,obs,"e"*64,{"1":card})
