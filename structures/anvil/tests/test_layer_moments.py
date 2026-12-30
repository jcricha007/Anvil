"""Independent isotropic limit and analytic two-layer energy checks."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_study as fs
from anvil.fitted_quadratic import elevate, MASS_WEIGHTS
from anvil.fitted_layer_moments import cut_moments, integrate, weights
from anvil.fitted_elasticity import gradients
from anvil.fitted_sections import run
from test_fitted_assembly import TET, fixture, mesh
from test_fitted_solvers import zone


def test_cut_tetra_with_quadratic_displacement():
    x, t = elevate(TET, np.arange(4).reshape(1, 4))
    g, v = gradients(x, t[:, :4])
    h = np.array([[0., 0., 0., 1.]])
    bottom = cut_moments(h, .5)
    full = cut_moments(h, 1.)
    assert weights(full)[0] == pytest.approx(MASS_WEIGHTS)
    assert weights(bottom).sum() == pytest.approx(.875)
    # Normalized height r=z/H has density 3(1-r)^2. With u_z=z²/(2H), strain = r.
    # Integral of strain² up to r is r³ - 1.5 r⁴ + .6 r⁵.
    u = np.zeros_like(x)
    u[:, 2] = x[:, 2]**2/.02
    def layer(E, m):
        D = np.diag([1., 1., 1., E, 1., 1.])
        return integrate(g, v, D, np.eye(3), m)[0]
    K = layer(2.e9, bottom)+layer(5.e9, full-bottom)
    partial = .5**3-1.5*.5**4+.6*.5**5
    local = u[t[0]].ravel()
    assert local@K@local == pytest.approx(v[0]*(2.e9*partial+5.e9*(.1-partial)), rel=1e-10)


@pytest.fixture
def quadratic(tmp_path, monkeypatch):
    settings = fixture(tmp_path/"kit")
    settings.element_type = "C3D10"
    settings.forces_n = {"A": [1., 0., -2.]}
    monkeypatch.setattr(fs, "generate", mesh)
    path, pin = fs.prepare(tmp_path/"kit", settings, tmp_path/"cases")
    return fs.study(path, solve_pin=pin, include_operators=True)


def test_quadratic_isotropic_limit(quadratic):
    r = run(quadratic, dict(sections={"A": zone()}), print)
    assert r["bindings"]["A"]["mass_kg"] == pytest.approx(.0002)
    exact = np.linalg.norm(quadratic["u"], axis=1).max()*1000
    assert r["motion_mm"]["A"] == pytest.approx(exact, rel=1.e-8)
    with pytest.raises(ValueError, match="Ply failure"):
        run(quadratic, dict(sections={"A": zone()}), print, assess=lambda *args: None)


def alloy():
    f = pytest.importorskip("skyfall.foundry")
    return dict(id="synthetic-test", revision=2, family="alloy", label="Unit fixture", grade="Demo only",
                form="Sheet", condition="Test", properties={key: dict(value=v, unit=f.PROPERTIES[key][1],
                    basis="synthetic_demo", conditions="Test only", source=dict(reference="software",
                    revision="2", locator="test")) for key, v in dict(density=2400., young_modulus=2.e9,
                    poisson_ratio=.2).items()})


def test_quadratic_foundry(quadratic):
    r = run(quadratic, dict(foundry={"A": alloy()}), print)
    assert r["bindings"]["A"]["mass_kg"] == pytest.approx(.0004)
    assert r["applied"]["force_n"] == pytest.approx([1., 0., -2.-.0006*9.80665])
