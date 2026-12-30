import json

import pytest

pytest.importorskip("scipy")
from anvil import fitted_correlation as fc
from anvil.fitted_study import prepare, study
from test_fitted_assembly import fixture, mesh


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr("anvil.fitted_study.generate", mesh)
    folder = tmp_path/"kit"
    cfg = fixture(folder)
    path, pin = prepare(folder, cfg, tmp_path/"studies")
    view = study(path, solve_pin=pin)
    fixture_data = dict(joint="A|B", hardware_revision="mock", material_lot="L1", source="manufactured",
                        geometry_and_layup="two tetrahedra", temperature_c=21., preload_n=0., fixture_n_mm=1e5,
                        direction=-1, axis="Z", force_uncertainty_n=.1, travel_uncertainty_mm=1e-6,
                        limit_n=5., provenance="manufactured")
    frozen = fc.fit(view, dict(fixture=fixture_data, fit=dict(specimen="a", travel_force=[
        [-.0015, -50], [-.003, -100], [-.0045, -150]])), print)
    header = ",".join(fc.fitted_validation.HEADER)
    check = dict(fixture=fixture_data, frozen=json.loads(json.dumps(frozen)),
                 check=dict(specimen="b", travel_force=[[-.0018, -60], [-.0024, -80], [-.0042, -140]]),
                 readings=header+"\nb,s1,A,0,0,0,Z,0,.1\nb,s2,A,5,0,0,Z,0,.1")
    return view, check


def test_frozen_signed_branch(case):
    v, q = case
    assert q["frozen"]["stiffness_n_mm"] == pytest.approx(50000.)
    result = fc.check(v, q, print)
    assert result["within_bounds"] and result["status"] == "manufactured"
    q["check"]["travel_force"][-1] = [-.0038, -100]
    row = fc.check(v, q, print)
    assert row["possible_slip_mm"] == pytest.approx(-.0028)
    assert not row["within_bounds"]


def test_scheduled_fastener_and_fixture_identity(case):
    v, q = case
    v["preview"]["data"]["audit"]["connectors"][0]["kind"] = "scheduled"
    frozen = fc.fit(v, q["frozen"], print)
    assert frozen["connector_kind"] == "scheduled"
    assert fc.check(v, dict(q, frozen=frozen), print)["within_bounds"]
    v["preview"]["sha256"] = "0"*64
    with pytest.raises(ValueError, match="changed"):
        fc.check(v, dict(q, frozen=frozen), print)


@pytest.mark.parametrize("fault", ["identity", "copy", "reused", "range", "axis", "duplicate", "rotation", "lot"])
def test_mismatch_rejected(case, fault):
    v, q = case
    if fault == "identity":
        q["frozen"]["stiffness_n_mm"] = 1.
    if fault == "copy":
        q["check"]["travel_force"] = q["frozen"]["fit"]["travel_force"]
    if fault == "reused":
        q["check"]["specimen"] = "A"
    if fault == "range":
        q["check"]["travel_force"][-1] = [-.006, -160]
    if fault == "axis":
        q["fixture"]["axis"] = "Y"
    if fault == "duplicate":
        q["readings"] = q["readings"].replace("s2", "s1")
    if fault == "rotation":
        q["readings"] = q["readings"].replace("5,0,0", "0,0,2")
    if fault == "lot":
        q["fixture"]["material_lot"] = "different"
    with pytest.raises(ValueError):
        fc.check(v, q, print)
