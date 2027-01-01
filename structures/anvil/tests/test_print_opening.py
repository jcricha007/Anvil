"""Analytic interface checks and synthetic opening experiments."""
import numpy as np
import pytest

from anvil.io import case_digest
from anvil.print_opening import OpeningTest, damage, run
from test_print_strength import case


def specimen(case, **changes):
    params = dict(card_sha256=case_digest(case.card), source="Synthetic regression only",
                  length_mm=60, width_mm=12, arm_thickness_mm=3, precrack_mm=15,
                  normal_stiffness_n_mm3=1000, normal_peak_mpa=10, fracture_energy_n_mm=.22,
                  elements=60, opening_mm=[i*.05 for i in range(1, 41)])
    return OpeningTest(**dict(params, **changes))


def test_bilinear_area_and_irreversible_unload(case):
    t = specimen(case)
    start, end = t.onset_gap, t.final_gap
    gap = np.array([0., start, (start+end)/2, end, 2*end])
    traction = t.normal_stiffness_n_mm3*gap*(1-damage(gap, 0., start, end))
    assert traction == pytest.approx([0., 10., 5., 0., 0.])
    assert np.sum(np.diff(gap)*(traction[1:]+traction[:-1])/2) == pytest.approx(t.fracture_energy_n_mm)
    assert damage(0., gap[2], start, end) == damage(gap[2], 0., start, end)
    assert damage(start, end, start, end) == 1.


def test_loss_of_bond_and_force_measurement(case):
    pred = run(case.card, specimen(case))
    rows = pred["history"]
    f = [r["force_n"] for r in rows]
    assert f[1] == pytest.approx(f[0]*2)
    assert rows[0]["max_damage"] == 0
    assert rows[-1]["released_length_mm"] > 0 and f[-1] < max(f)
    assert np.all(np.diff([r["released_length_mm"] for r in rows]) >= 0)
    assert all(r["balance_error_n"] <= 1e-6*r["force_n"] for r in rows)
    observed = run(case.card, specimen(case, measured_force_n=[v+2. for v in f]))
    assert observed["rmse_n"] == pytest.approx(2.)
    assert observed["peak_difference_n"] == pytest.approx(-2.)


@pytest.mark.parametrize("updates", [dict(fracture_energy_n_mm=.04), dict(precrack_mm=60.),
                                      dict(opening_mm=[1., .5]), dict(measured_force_n=[1.]),
                                      dict(card_sha256="wrong")])
def test_reject_unphysical_or_stale_input(case, updates):
    with pytest.raises(ValueError):
        run(case.card, specimen(case, **updates))
