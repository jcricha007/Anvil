"""Check signs of geometric stiffness, dynamic equilibrium and exact pulse limits."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_dynamics as dyn, fitted_modes, fitted_study
from anvil.fitted_report import layers
from test_fitted_program import solved, run
from test_layer_moments import quadratic


def test_constant_and_ramp():
    w = 2*np.pi*10.
    t = np.arange(101)*.001
    step = np.array(list(dyn.history([10.], 0., .001, np.ones(len(t)))))[:, 0]
    ramp = np.array(list(dyn.history([10.], 0., .001, t)))[:, 0]
    np.testing.assert_allclose(step, 1-np.cos(w*t), atol=1.e-12)
    np.testing.assert_allclose(ramp, t-np.sin(w*t)/w, atol=1.e-12)


def test_prestress_sign_and_tangent(quadratic):
    # Prescribe an independent hydrostatic tensile stress for this stiffness test.
    v = dict(quadratic, u=quadratic["x"]*.0001)
    def first(p):
        return fitted_modes.run(v, {"count": 2}, print, prestress=p)["modes"][0]["frequency_hz"]
    assert first(-1.) < first(0.) < first(1.)
    with pytest.raises(ValueError, match="unstable"):
        first(-1.e5)


def test_spectrum_and_pulse(solved):
    p = dict(count=12, damping_ratio=.02, prestress_factor=0.)
    s = run(solved, "loaded_sweep", **p, excitation=[[0., 2., 45.], [10., 0., 0.]])
    u = fitted_study.study(solved["directory"])["report"]["max_displacement_m"]
    assert s["samples"][0]["peak_mm"] == pytest.approx(u*2000)
    assert abs(s["samples"][0]["phase_deg"]) == pytest.approx(135.)
    assert s["samples"][1]["phase_deg"] is None
    assert s["static_compliance_fraction"] == pytest.approx(1.)
    assert layers(dict(study="loaded_sweep", results=s))
    t = run(solved, "pulse", **dict(p, prestress_factor=1.), step_s=1.e-6,
            multipliers=[0., 1., 0., 0., 0.])
    assert t["samples"][0]["peak_mm"] == 0.
    assert t["samples"][-1]["peak_mm"] > 0.
    assert t["largest_sample"]["members_mm"]["B"] == 0.
    assert layers(dict(study="pulse", results=t))


@pytest.mark.parametrize("rows", [[[1., 1., 0.], [1., 2., 0.]], [[1., -1., 0.]], [[0., 0., 0.]]])
def test_bad_spectrum(solved, rows):
    with pytest.raises(ValueError):
        run(solved, "loaded_sweep", count=4, damping_ratio=.02, prestress_factor=1., excitation=rows)
