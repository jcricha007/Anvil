from pathlib import Path
import numpy as np
import pytest
from anvil.harmonic import (
    HarmonicRequest, modal_harmonic_response, component_fields, physical_field,
    reconstruct_harmonic,
)


def sdof(hz=(1.,), damping=.05, force=1.):
    return modal_harmonic_response([10.], [[1.]], [[2.]], [[200.]], [force], hz, damping)


def test_sdof_closed_form_resonance_and_asymptotes():
    hz = [1e-7, 10 / (2 * np.pi), 1e7]
    u = sdof(hz)["displacement_m"][:, 0]
    assert u[0].real == pytest.approx(1 / 200, rel=1e-12)
    assert u[1] == pytest.approx(-1j / 20)
    assert np.angle(u[1]) == pytest.approx(-np.pi / 2)
    assert u[-1].real == pytest.approx(-1 / (2 * (2 * np.pi * hz[-1])**2), rel=1e-12)
    result = sdof(hz)
    np.testing.assert_allclose(result["velocity_m_s"][:, 0], 1j * 2*np.pi*np.array(hz)*u)
    np.testing.assert_allclose(result["acceleration_m_s2"][:, 0], -(2*np.pi*np.array(hz))**2*u)
    assert not result["native_harmonic_executed"]


def test_mdof_independent_dynamic_stiffness_and_power():
    scipy = pytest.importorskip("scipy.linalg")
    m = np.array([[2., .3], [.3, 1.]])
    k = np.array([[60., -20.], [-20., 40.]])
    lam, phi = scipy.eigh(k, m)
    w = np.sqrt(lam)
    z, force, hz = .08, np.array([3., -1.]), [.1, .6, 1., 4.]
    c = m @ phi @ np.diag(2*z*w) @ phi.T @ m
    result = modal_harmonic_response(w, phi, m, k, force, hz, z)
    for i, frequency in enumerate(hz):
        om = 2*np.pi*frequency
        expected = np.linalg.solve(k - om**2*m + 1j*om*c, force)
        u, v = result["displacement_m"][i], result["velocity_m_s"][i]
        np.testing.assert_allclose(u, expected, rtol=2e-14, atol=1e-15)
        assert .5*np.real(np.vdot(v, force)) == pytest.approx(.5*np.real(np.vdot(v, c@v)), rel=1e-13)
    scaled = modal_harmonic_response(w, phi*[-12., .03], m, k, 2*force, hz, z)
    np.testing.assert_allclose(scaled["displacement_m"], 2*result["displacement_m"], rtol=1e-13)


def test_repeated_modes_rotation_and_antiresonance():
    angle = .73
    rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    a = modal_harmonic_response([4., 4.], np.eye(2), np.eye(2), 16*np.eye(2), [1., 0.], [.2, 1.], .03)
    b = modal_harmonic_response([4., 4.], rotation, np.eye(2), 16*np.eye(2), [1., 0.], [.2, 1.], .03)
    np.testing.assert_allclose(a["displacement_m"], b["displacement_m"], atol=2e-17)
    assert component_fields(a["displacement_m"])["phase_rad"][0][1] is None
    # A damped two-mode antiresonance is a minimum, not an exact zero.
    phi = np.array([[1., 1.], [1., -1.]])/np.sqrt(2)
    w = np.array([2., 5.])
    k = phi @ np.diag(w*w) @ phi.T
    anti = np.sqrt((4+25)/2)/(2*np.pi)
    hz = [2/(2*np.pi), anti, 5/(2*np.pi)]
    result = modal_harmonic_response(w, phi, np.eye(2), k, [1., 0.], hz, .001)
    assert abs(result["displacement_m"][1, 0]) < .001*min(abs(result["displacement_m"][[0, 2], 0]))


def test_components_and_phase_selected_physical_fields():
    z = np.array([1+2j, 0, -2j])
    fields = component_fields(z)
    assert fields["amplitude"] == pytest.approx([np.sqrt(5), 0, 2])
    assert fields["phase_rad"][1] is None
    np.testing.assert_allclose(physical_field(z, 0), [1, 0, 0])
    np.testing.assert_allclose(physical_field(z, np.pi/2), [-2, 0, 2], atol=1e-15)
    assert component_fields(0j)["phase_rad"] is None


@pytest.mark.parametrize("hz", [[], [0], [-1], [2, 1], [1, 1], [float("nan")], [float("inf")], [1e10], np.arange(1, 303), [[1]], [1j]])
def test_reject_frequency_contract(hz):
    with pytest.raises((ValueError, TypeError)):
        sdof(hz)


@pytest.mark.parametrize("damping", [0, -.1, .51, float("nan"), [0.1]])
def test_reject_damping(damping):
    with pytest.raises(ValueError):
        sdof(damping=damping)


@pytest.mark.parametrize("key,value", [
    ("omega_rad_s", [0]), ("omega_rad_s", [11]), ("omega_rad_s", [np.inf]),
    ("shapes", [[0.]]), ("shapes", [[1., 2.]]), ("shapes", [[1j]]),
    ("mass", [[-2.]]), ("mass", [[1., 0.]]), ("stiffness", [[0.]]),
    ("force", [np.nan]), ("force", [[1.]]),
])
def test_reject_invalid_basis(key, value):
    args = dict(omega_rad_s=[10.], shapes=[[1.]], mass=[[2.]], stiffness=[[200.]], force=[1.], frequencies_hz=[1.], damping_ratio=.05)
    args[key] = value
    with pytest.raises(ValueError):
        modal_harmonic_response(**args)


def test_reject_nonorthogonal_basis_and_nonsymmetric_matrix():
    with pytest.raises(ValueError, match="orthogonality"):
        modal_harmonic_response([2., 2.], [[1., 1.], [0., 1.]], np.eye(2), 4*np.eye(2), [1., 0.], [1.], .02)
    with pytest.raises(ValueError, match="symmetric"):
        modal_harmonic_response([2., 2.], np.eye(2), [[1., .1], [0., 1.]], 4*np.eye(2), [1., 0.], [1.], .02)


FIXTURE = Path(__file__).parent / "fixtures/eigen_native/modal"


def native_request():
    from anvil.eigen_archives import read_eigen_run
    from anvil.solids import SolidForce
    loaded = read_eigen_run(FIXTURE)
    er = loaded["request"]
    case = er.case.model_copy(deep=True)
    fixed = {s.node for s in case.supports}
    node = next(i for i in range(len(case.mesh.nodes)) if i not in fixed)
    case.forces = [SolidForce(node=node, force_n=(0., 0., -1.))]
    return HarmonicRequest(case=case, density_kg_m3=er.density_kg_m3, modes=er.modes,
                           timeout_s=er.timeout_s, frequencies_hz=[10., 100.])


def test_recorded_native_adapter_constrained_zero_and_provenance():
    r = native_request()
    result = reconstruct_harmonic(r, FIXTURE)
    assert result["provenance"] == "replay_checked_native_eigenbasis_modal_reconstruction"
    assert not result["native_harmonic_executed"]
    for support in r.case.supports:
        for key in ("displacement_m", "velocity_m_s", "acceleration_m_s2"):
            assert np.all(result[key][:, support.node, np.array(support.dofs)-1] == 0)
    zero = reconstruct_harmonic(r.model_copy(update={"load_factor": 0}), FIXTURE)
    assert np.all(zero["displacement_m"] == 0)
    with pytest.raises(ValueError, match="match"):
        reconstruct_harmonic(r.model_copy(update={"density_kg_m3": r.density_kg_m3*2}), FIXTURE)


def test_request_and_budget_rejections(monkeypatch):
    import anvil.harmonic as module
    r = native_request()
    for update in ({"damping_ratio": 0}, {"frequencies_hz": [1, 1]}, {"modes": 0}):
        with pytest.raises(ValueError):
            HarmonicRequest.model_validate(r.model_dump() | update)
    from anvil.solids import SolidForce
    case = r.case.model_copy(deep=True)
    support = case.supports[0]
    force = [0., 0., 0.]
    force[support.dofs[0]-1] = 1
    case.forces = [SolidForce(node=support.node, force_n=tuple(force))]
    with pytest.raises(ValueError, match="constrained"):
        HarmonicRequest.model_validate(r.model_dump() | {"case": case})
    monkeypatch.setattr(module, "MAX_COMPONENT_SAMPLES", 1)
    with pytest.raises(ValueError, match="budget"):
        HarmonicRequest.model_validate(r.model_dump())
    with pytest.raises(ValueError, match="budget"):
        sdof([1., 2.])



def test_recorded_native_modal_selective_qualification():
    from anvil.harmonic_acceptance import qualify_harmonic_basis
    report = qualify_harmonic_basis(FIXTURE)
    assert report["passed"]
    assert not report["native_harmonic_executed"]
    assert max(report["displacement_relative_errors"]) <= report["tolerance"]


def test_adapter_rejects_tampered_source(tmp_path):
    import shutil
    r = native_request()
    source = tmp_path / 'eigen'
    shutil.copytree(FIXTURE, source)
    with (source / 'native/model.dat').open('ab') as stream:
        stream.write(b'\nchanged\n')
    with pytest.raises(ValueError):
        reconstruct_harmonic(r, source)


@pytest.mark.parametrize('value', [complex(float('nan'), 0), complex(0, float('inf'))])
def test_reject_invalid_phasor(value):
    with pytest.raises(ValueError):
        component_fields(value)
    with pytest.raises(ValueError):
        physical_field(value, 0)


def test_reject_overflow_from_finite_phasor_components():
    value = complex(1.7e308, 1.7e308)
    assert np.isfinite(value)
    with pytest.raises(ValueError, match="amplitudes must be finite"):
        component_fields(value)
    with pytest.raises(ValueError, match="physical fields must be finite"):
        physical_field(value, -np.pi / 4)
    # Large but representable outputs remain supported.
    assert component_fields(1e308 + 0j)["amplitude"] == 1e308
    assert physical_field(1e308 + 0j, 0) == 1e308
