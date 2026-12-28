"""Physical acceptance tests against upstream SolidsPy, not a mock solver."""

from copy import deepcopy

import numpy as np
import pytest

pytest.importorskip("solidspy")

from anvil import AnalysisCase, solve_case
from anvil.cases import rectangular_case
from anvil.io import case_digest


@pytest.fixture
def tension():
    return rectangular_case(mode="tension", nx=4, ny=2, force_n=1000)


def changed(case, **updates):
    data = case.model_dump()
    data.update(updates)
    return AnalysisCase.model_validate(data)


def test_constant_stress_patch_exact_solution(tension):
    result = solve_case(tension)
    sigma = 1000/(0.1*0.005)
    strain = sigma/70e9
    xy = np.array(tension.nodes)
    exact = xy*np.array([strain, -0.33*strain])
    np.testing.assert_allclose(result.displacement_m, exact, rtol=1e-10, atol=1e-16)
    np.testing.assert_allclose(np.array(result.element_stress_pa)[:, 0], sigma, rtol=1e-10)
    np.testing.assert_allclose(np.array(result.element_stress_pa)[:, 1:], 0, atol=1e-7)
    np.testing.assert_allclose(result.element_strain, np.tile([strain, -0.33*strain, 0], (16, 1)), atol=1e-15)
    np.testing.assert_allclose(result.element_von_mises_pa, sigma, rtol=1e-10)
    np.testing.assert_allclose(np.sum(result.reaction_n, axis=0), [-1000, 0], atol=1e-8)
    assert result.strain_energy_j == pytest.approx(0.5*1000*strain*0.5, rel=1e-10)
    assert result.free_residual_relative < 1e-10
    assert result.force_balance_relative < 1e-10
    assert result.moment_balance_relative < 1e-10
    assert result.backend == "solidspy"
    assert result.backend_version == "1.1.0.post1"
    assert result.case_sha256 == case_digest(tension)


def test_thickness_and_load_scaling(tension):
    first = solve_case(tension)
    thick = solve_case(changed(tension, thickness_m=tension.thickness_m*2))
    np.testing.assert_allclose(np.array(thick.displacement_m)*2, first.displacement_m, atol=1e-15)
    np.testing.assert_allclose(np.array(thick.element_stress_pa)*2, first.element_stress_pa, atol=1e-7)
    np.testing.assert_allclose(thick.reaction_n, first.reaction_n, atol=1e-8)
    loads = [dict(load, fx_n=load["fx_n"]*2, fy_n=load["fy_n"]*2) for load in tension.model_dump()["loads"]]
    doubled = solve_case(changed(tension, loads=loads))
    np.testing.assert_allclose(doubled.displacement_m, np.array(first.displacement_m)*2, atol=1e-15)
    assert doubled.strain_energy_j == pytest.approx(first.strain_energy_j*4)


def test_repeated_loads_accumulate_and_support_loads_are_reactions(tension):
    first = solve_case(tension)
    data = tension.model_dump()
    split = []
    for load in data["loads"]:
        half = dict(load, fx_n=load["fx_n"]/2)
        split.extend([half, deepcopy(half)])
    split.append({"node": 0, "fx_n": 55, "fy_n": -13})
    result = solve_case(changed(tension, loads=split))
    np.testing.assert_allclose(result.displacement_m, first.displacement_m, atol=1e-15)
    np.testing.assert_allclose(np.sum(result.reaction_n, axis=0), [-1055, 13], atol=1e-8)


def test_small_si_geometry_and_translation(tension):
    result = solve_case(tension)
    small = changed(tension, nodes=(np.array(tension.nodes)*1e-4).tolist())
    scaled_result = solve_case(small)
    np.testing.assert_allclose(scaled_result.displacement_m, result.displacement_m, atol=1e-15)
    np.testing.assert_allclose(scaled_result.element_von_mises_pa, np.array(result.element_von_mises_pa)*1e4, rtol=1e-10)
    moved = solve_case(changed(tension, nodes=(np.array(tension.nodes) + [500, -100]).tolist()))
    np.testing.assert_allclose(moved.displacement_m, result.displacement_m, rtol=1e-8, atol=1e-15)


def test_zero_load_and_all_fixed_are_valid(tension):
    zero = solve_case(changed(tension, loads=[]))
    assert zero.max_displacement_m == 0
    assert zero.max_von_mises_pa == 0
    fixed = changed(tension, constraints=[{"node": i, "ux": True, "uy": True} for i in range(len(tension.nodes))])
    result = solve_case(fixed)
    assert result.max_displacement_m == 0
    np.testing.assert_allclose(np.sum(result.reaction_n, axis=0), [-1000, 0], atol=1e-12)


def test_slender_cantilever_refines_toward_beam_deflection():
    # Euler-Bernoulli is an approximate reference for 2D elasticity. Use a
    # slender L/h=10 member; compare displacement, not clamp stress singularities.
    exact = 100*1.0**3/(3*70e9*(0.005*0.1**3/12))
    errors = []
    for nx, ny in [(20, 2), (40, 4), (80, 8)]:
        case = rectangular_case(length_m=1, nx=nx, ny=ny)
        result = solve_case(case)
        ids = [i for i, (x, _) in enumerate(case.nodes) if x == 1]
        tip = abs(np.mean(np.array(result.displacement_m)[ids, 1]))
        errors.append(abs(tip/exact - 1))
        assert result.force_balance_relative < 1e-8
    assert errors[2] < errors[1] < errors[0]
    assert errors[-1] < 0.05


def test_mechanism_is_not_silently_accepted():
    # Two bodies sharing only one node can hinge even with global rigid modes
    # restrained. The numerical equilibrium guard must reject a loaded mechanism.
    case = AnalysisCase.model_validate({
        "material": {"young_modulus_pa": 70e9, "poisson_ratio": 0.3}, "thickness_m": 0.01,
        "nodes": [[0, 0], [1, 0], [0, 1], [2, 0], [2, 1]],
        "triangles": [[0, 1, 2], [1, 3, 4]],
        "constraints": [{"node": 0, "ux": True, "uy": True}, {"node": 2, "ux": True}],
        "loads": [{"node": 4, "fy_n": -1}]})
    from anvil import SolveError
    with pytest.raises(SolveError):
        solve_case(case)
