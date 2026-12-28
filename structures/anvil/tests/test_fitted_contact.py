"""Clearance and compression-only bearing with a floating bolt."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from scipy import sparse
from anvil.fitted_bearing import Bolt, BearingSystem
from anvil.fitted_contact import solve, radial_operator, trial
from test_fitted_transfer import fixture


def system(clearance=.1):
    x, kit, row, h, faces = fixture()
    row["diameter_mm"] = 2.-clearance*2
    bolt = Bolt(x, kit, row, h, faces.__getitem__, 1.e7)
    # Identical independent radial supports to ground, with a fixed reference node.
    base = sparse.eye(x.size+3, format="csr")*1.e6
    return x, bolt, BearingSystem(base, [bolt])


@pytest.mark.parametrize("squeeze", [False, True])
def test_symmetric_gap_matches_closed_form(squeeze):
    x, b, K = system()
    load = np.zeros((len(x)+1, 3))
    # Uniform expansion is free. Uniform squeeze closes the 0.1 mm gap.
    load[b.nodes] = b.radial*(-200. if squeeze else 200.)
    u, reaction, report = solve(K, load, np.array([len(x)]))
    stiffness = np.einsum("ni,nij,nj->n", b.radial, b.blocks, b.radial)
    expected = (-(200.+stiffness*.0001)/(1.e6+stiffness) if squeeze else np.full(len(x), .0002))
    np.testing.assert_allclose(u[b.nodes], expected[:, None]*b.radial, atol=1.e-11)
    assert report["relative_residual"] < 1.e-6
    for part in report["fasteners"][0]["members"].values():
        assert part["active_area_fraction"] == pytest.approx(float(squeeze))
        assert (part["peak_pressure_pa"] > 0) == squeeze
    assert not reaction.any()


def test_lateral_contact_is_partial_and_balanced():
    x, b, K = system()
    load = np.zeros((len(x)+1, 3))
    load[:len(x)//2, 0] = 500.
    load[len(x)//2:-1, 0] = -500.
    u, _, out = solve(K, load, np.array([len(x)]))
    a, c = out["fasteners"][0]["members"].values()
    assert 0 < a["active_area_fraction"] < 1
    assert 0 < c["active_area_fraction"] < 1
    assert a["radial_force_n"][0] < 0
    np.testing.assert_allclose(np.add(a["radial_force_n"], c["radial_force_n"]), 0., atol=1.e-4)
    assert np.max(np.abs(u[:, 0])) <= .00051


def test_no_missing_geometry_or_free_flight():
    x, b, K = system()
    b.clearance_mm = None
    with pytest.raises(ValueError, match="diameter"):
        radial_operator(K, K.upper().shape[0])
    with pytest.raises(ValueError, match="restrained"):
        solve(K, np.zeros((len(x)+1, 3)), np.array([], dtype=int))
    with pytest.raises(ValueError, match="restrained"):
        trial(dict(preview=dict(data=dict(setup=dict(supports=[], free_flight=True, distributed_bearing=True,
                                                      reviewed_step_sha256="a"*64)))))


def test_no_adhesion_and_failure_is_explicit(monkeypatch):
    from anvil import fitted_contact
    x, b, K = system()
    load = np.zeros((len(x)+1, 3))
    load[b.nodes] = b.radial*10.
    reference = load.copy()
    disp, _, report = solve(K, load, np.array([len(x)]))
    np.testing.assert_array_equal(reference, load)
    np.testing.assert_allclose(disp, load/1.e6, atol=1.e-10)
    assert all(side["peak_pressure_pa"] == 0 for side in report["fasteners"][0]["members"].values())
    # A fabricated projected solution must fail the full residual check.
    monkeypatch.setattr(fitted_contact, "_slacks",
                        lambda B, *args: (np.ones(B.shape[0]), 1))
    with pytest.raises(ValueError, match="equilibrate"):
        solve(K, load, np.array([len(x)]))


def test_floating_member_crosses_gap_and_reacts_through_pin():
    x, b, K = system()
    n = len(x)//2
    # The second grip is free to translate in X until a wall touches.
    drift = np.zeros(K.shape[0])
    drift[3*n:6*n:3] = 1./np.sqrt(n)
    base = sparse.eye(K.shape[0], format="csr")-sparse.csr_matrix(np.outer(drift, drift))
    K.base = 1.e8*base
    load = np.zeros((len(x)+1, 3))
    load[n:2*n, 0] = 1./n
    fixed = np.r_[np.arange(n), len(x)]
    u, reaction, report = solve(K, load, fixed)
    assert u[n:2*n, 0].mean() >= .0002
    assert reaction[:, 0].sum() == pytest.approx(-1., abs=1.e-5)
    assert report["relative_residual"] < 1.e-5
    for side in report["fasteners"][0]["members"].values():
        assert 0. < side["active_area_fraction"] < 1.
