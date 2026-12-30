import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_study, fitted_vibration as vib
from anvil.fitted_report import layers
from test_fitted_program import solved, run


def test_full_basis_matches_static_and_scales(solved):
    params = dict(count=12, damping_ratio=.02, scale=1., frequencies_hz=[0., 50., 100.])
    sweep = run(solved, "vibration", **params)
    view = fitted_study.study(solved["directory"])
    assert sweep["samples"][0]["peak_mm"] == pytest.approx(view["report"]["max_displacement_m"]*1000)
    assert sweep["static_compliance_fraction"] == pytest.approx(1.)
    twice = run(solved, "vibration", **dict(params, scale=2.))
    assert twice["largest_sample"]["peak_mm"] == pytest.approx(2*sweep["largest_sample"]["peak_mm"])
    assert layers(dict(study="vibration", results=twice))
    with pytest.raises(ValueError, match="increasing"):
        run(solved, "vibration", **dict(params, frequencies_hz=[10., 0.]))
    with pytest.raises(ValueError):
        run(solved, "vibration", **dict(params, damping_ratio=0.))


def test_resonant_gain_phase_and_truncation(monkeypatch):
    def oscillator(view, options, progress, collect):
        collect(np.array([[1., 0., 0.]]), 1., (2*np.pi*10)**2)
        return dict(modes=[dict(frequency_hz=10.)])
    monkeypatch.setattr(vib.fitted_modes, "run", oscillator)
    f = np.array([[1., 0., 0.]])
    v = dict(applied=f, u=f/(20*np.pi)**2, preview=dict(data=dict(bodies=[dict(name="A", start=0, end=1)])))
    r = vib.run(v, dict(count=1, damping_ratio=.025, frequencies_hz=[0., 10., 20.], scale=1.), print)
    assert r["largest_sample"]["peak_mm"] == pytest.approx(20*r["samples"][0]["peak_mm"])
    assert r["largest_sample"]["phase_deg"] == pytest.approx(-90.)
    assert r["warnings"]


def test_tracking_reordered_reversed_and_ambiguous():
    a = [[1., 0.], [0., 1.]]
    swap = vib.match(a, [[0., 3.], [-.5, 0.]])
    assert [r["current"] for r in swap] == [2, 1]
    assert not any(r["ambiguous"] for r in swap)
    assert all(r["ambiguous"] for r in vib.match(a, [[1., 1.], [1., -1.]]))
    with pytest.raises(ValueError, match="invisible"):
        vib.match(a, [[1., 0.], [0., 0.]])
