import numpy as np
import pytest
from anvil.forced_dynamics import (
    default_forced_request,
    ForcedDynamicsRequest,
    oscillator_state,
    reference_history,
)
from anvil.forced_dynamics_results import dat_rounding_bound
from anvil.forced_dynamics_studies import ForcedModeStudy
from anvil.forced_dynamics_native import forced_decks
from anvil.solids import elasticity, strain_vector


@pytest.mark.parametrize("damping", [0, 0.02, 0.5])
def test_oscillator_against_independent_augmented_matrix_exponential(damping):
    expm = pytest.importorskip("scipy.linalg").expm
    for w in [10.0, 1743.0]:
        q, v, p, slope, dt = 0.02, -0.4, 2.0, -3.0, 0.0003
        a = np.array(
            [[0, 1, 0, 0], [-w * w, -2 * damping * w, 1, 0], [0, 0, 0, 1], [0, 0, 0, 0]]
        )
        expected = expm(a * dt) @ np.array([q, v, p, slope])
        actual = oscillator_state(
            np.array([w]),
            damping,
            np.array([q]),
            np.array([v]),
            np.array([p]),
            np.array([slope]),
            dt,
        )
        np.testing.assert_allclose(
            np.array(actual).ravel(), expected[:2], rtol=2e-12, atol=1e-13
        )


@pytest.mark.parametrize("damping", [0, 0.1])
def test_work_dissipation_balance_and_sampling_invariance(damping):
    w = np.array([30.0, 70.0])
    p = np.array([2.0, -4.0])
    factors = [0, 1, 0, 0, 0, 0]
    coarse = reference_history(w, damping, p, 0.05, factors)
    fine = reference_history(
        w, damping, p, 0.025, np.interp(np.arange(11) / 2, np.arange(6), factors)
    )
    for a, b in zip(coarse, fine[1::2]):
        np.testing.assert_allclose(a["q"], b["q"], rtol=2e-12, atol=1e-14)
        e = 0.5 * (a["v"] @ a["v"] + (w * a["q"]) @ (w * a["q"]))
        assert e + a["loss"] == pytest.approx(a["work"], rel=1e-11, abs=1e-13)
    if damping:
        assert coarse[-1]["loss"] > coarse[1]["loss"] > 0
    else:
        assert coarse[-1]["loss"] == 0


def test_print_roundoff_is_propagated_through_derivative_and_constitutive_map():
    r = default_forced_request()
    c = elasticity(r.case.material)
    rng = np.random.default_rng(35)
    # Rotations are much larger than the bending strain; absolute DAT
    # resolution must be propagated rather than inferred from final stress.
    u = rng.normal(size=(10, 3)) * np.array([1e-6, 1e-9, 1e-4])
    u = np.array([[float(f"{v:.6E}") for v in row] for row in u])
    g = rng.normal(size=(10, 3)) * 200
    bound = dat_rounding_bound(u)
    np.testing.assert_allclose(dat_rounding_bound([0, 1e-4, 9e-5]), [0, 5e-11, 5e-12])
    stress_bound = abs(c) @ strain_vector(bound, abs(g))
    for _ in range(30):
        delta = rng.uniform(-1, 1, size=u.shape) * bound
        error = abs(c @ (strain_vector(u + delta, g) - strain_vector(u, g)))
        assert np.all(error <= stress_bound * 1.000001)


@pytest.mark.parametrize(
    "key,value",
    [
        ("density_kg_m3", 0),
        ("modes", 0),
        ("modes", True),
        ("modes", 21),
        ("damping_ratio", -0.1),
        ("damping_ratio", 0.51),
        ("dt_s", 0),
        ("dt_s", float("nan")),
        ("load_factors", [1]),
        ("load_factors", [0] * 302),
        ("load_factors", [0, float("inf"), 0]),
        ("initial_velocity", [1, 0, 0]),
    ],
)
def test_contract_refusals(key, value):
    data = default_forced_request().model_dump()
    data[key] = value
    with pytest.raises(ValueError):
        ForcedDynamicsRequest.model_validate(data)


def test_load_and_study_contracts():
    r = default_forced_request()
    d = r.model_dump()
    d["case"]["surface_loads"] = []
    with pytest.raises(ValueError, match="nonzero"):
        ForcedDynamicsRequest.model_validate(d)
    d["case"]["forces"] = [dict(node=r.case.supports[0].node, force_n=[1, 0, 0])]
    with pytest.raises(ValueError, match="constrained"):
        ForcedDynamicsRequest.model_validate(d)
    d = r.model_dump()
    d["case"]["surface_loads"] = [dict(region="xmax", pressure_pa=100)]
    with pytest.raises(ValueError, match="pressure"):
        ForcedDynamicsRequest.model_validate(d)
    for counts in [[6, 6, 12], [12, 6, 20], [4, 8, 12], [6, 12, 21]]:
        with pytest.raises(ValueError):
            ForcedModeStudy(response=r, mode_counts=counts)


def test_deck_initial_state_and_loading():
    r = default_forced_request()
    decks = forced_decks(r)
    assert "*FREQUENCY, STORAGE=YES" in decks["native"]
    assert "SOLVER=MATRIXSTORAGE" in decks["matrices"]
    assert "*MODAL DYNAMIC\n" in decks["dynamic"] and "DIRECT=" not in decks["dynamic"]
    assert (
        "*MODAL DAMPING" in decks["dynamic"]
        and "*CLOAD, AMPLITUDE=HISTORY" in decks["dynamic"]
    )
    assert (
        "*INITIAL CONDITIONS" not in decks["dynamic"]
        and "NLGEOM" not in decks["dynamic"]
    )
    assert all(
        len(value.strip()) <= 20
        for line in decks["dynamic"].splitlines()
        if line and not line.startswith("*")
        for value in line.split(",")
        if value.strip() and value.strip()[0].isdigit()
    )
