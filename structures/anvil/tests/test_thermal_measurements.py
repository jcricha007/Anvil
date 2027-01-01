import pytest

from anvil import thermal_measurements as measurements, fitted_thermal_check as check


@pytest.mark.parametrize("order",[4,10])
def test_film_readings(order):
    v = check.slab(order)
    item = dict(sensor="T1",member="Slab",point_mm=[5.,3.,4.],temperature_k=315.,
                step=0,uncertainty_k=.02)
    case = dict(environment=check.inputs(), provenance="manufactured",source="analytic",
                specimen="film", temperature_limit_k=.03, conductance_limit_pct=5.,joints={},readings=[item])
    result = measurements.run(v,case,print)
    assert result["within_bounds"] and result["disposition"]=="software check only"
    assert result["readings"][0]["predicted_k"] == pytest.approx(315.)
    item.update(uncertainty_k=.04)
    assert not measurements.run(v,case,print)["within_bounds"]
    case["readings"].append(item)
    with pytest.raises(ValueError,match="sensor"):
        measurements.run(v,case,print)
    case["environment"]["conductance_w_k"]["joint"]=5.
    case["joints"]["joint"]=dict(heat_w=2.,drop_k=.4,uncertainty_w_k=.01,specimen="film")
    with pytest.raises(ValueError,match="independent joint"):
        measurements.run(v,case,print)
