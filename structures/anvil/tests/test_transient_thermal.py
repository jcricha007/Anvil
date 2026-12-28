import itertools
from pathlib import Path
import numpy as np
import pytest
from pydantic import ValidationError
from anvil.solids import shape
from anvil.thermal_solids import SolidThermalCase
from anvil.transient_thermal import (
    TransientThermalCase,
    CAPACITY_REFERENCE,
    storage_rates,
    transient_result,
)
from anvil.transient_thermal_native import transient_input_files
from anvil.transient_thermal_studies import refined_case, TransientThermalStudy


@pytest.fixture
def case():
    steady = SolidThermalCase.model_validate_json(
        (
            Path(__file__).parent
            / "fixtures/thermal_solid_native/composite/request.json"
        ).read_bytes()
    )
    d = steady.model_dump()
    d.update(
        kind="transient_thermal_solid",
        time_points_s=[0, 1, 3],
        initial_temperature_k=300,
        boundaries=[],
    )
    for b in d["bodies"]:
        b.update(
            density_kg_m3=1000, specific_heat_j_kgk=1000, heat_source_w_m3=[1e6] * 3
        )
    return TransientThermalCase.model_validate(d)


def test_exact_capacity_against_independent_duffy_quadrature():
    # Five-point tensor Gauss integration after a cube-to-tetrahedron map.
    q, w = np.polynomial.legendre.leggauss(5)
    q, w = (q + 1) / 2, w / 2
    expected = np.zeros((10, 10))
    for i, j, k in itertools.product(range(5), repeat=3):
        u, v, z = q[i], (1 - q[i]) * q[j], (1 - q[i]) * (1 - q[j]) * q[k]
        n, _ = shape([1 - u - v - z, u, v, z])
        expected += np.outer(n, n) * w[i] * w[j] * w[k] * (1 - q[i]) ** 2 * (1 - q[j])
    np.testing.assert_allclose(CAPACITY_REFERENCE, expected, rtol=2e-14, atol=1e-17)
    assert np.linalg.eigvalsh(CAPACITY_REFERENCE).min() > 0
    assert CAPACITY_REFERENCE.sum() == pytest.approx(1 / 6)


def test_insulated_exact_uniform_heating_and_storage(case):
    n = len(case.mesh.nodes)
    r = transient_result(case, [np.full(n, 301), np.full(n, 303)])
    assert r["passed"]
    assert r["steps"][-1]["stored_energy_change_j"] == pytest.approx(120)
    assert r["steps"][-1]["integrated_heat_into_solid_j"] == pytest.approx(120)
    assert (
        max(abs(i["heat_into_a_w"]) for s in r["steps"] for i in s["interfaces"])
        < 1e-10
    )
    rate, energy = storage_rates(case, np.full(n, 300), np.full(n, 301), 1)
    np.testing.assert_allclose(energy, [16, 24], atol=1e-10)
    assert rate.sum() == pytest.approx(40)


def test_time_dependent_source_uses_endpoint_rule(case):
    for b in case.bodies:
        b.heat_source_w_m3 = [0, 1e6, 3e6]
    r = transient_result(
        case, [np.full(len(case.mesh.nodes), 301), np.full(len(case.mesh.nodes), 307)]
    )
    assert r["passed"]
    assert r["steps"][-1]["stored_energy_change_j"] == pytest.approx(280)
    # Continuous integral is 180 J. BDF1 does not claim that temporal accuracy.
    assert r["steps"][-1]["integrated_heat_into_solid_j"] != pytest.approx(180)


def test_local_perturbation_rejected_despite_small_global_energy(case):
    n = len(case.mesh.nodes)
    t = np.full(n, 301.0)
    t[n // 2] += 0.02
    r = transient_result(case, [t, np.full(n, 303.0)])
    assert not r["passed"]
    assert any(
        s["checks"]["free_heat_residual_w"] > s["check_limits"]["free_heat_residual_w"]
        for s in r["steps"]
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "density",
        "capacity",
        "times",
        "start",
        "size",
        "source",
        "initial",
        "overlap",
        "temperature",
        "unknown",
        "curve",
        "partition",
        "junction",
        "kind",
        "integration",
    ],
)
def test_contract_refusals(case, mutation):
    d = case.model_dump()
    if mutation == "density":
        d["bodies"][0]["density_kg_m3"] = 0
    elif mutation == "capacity":
        d["bodies"][0]["specific_heat_j_kgk"] = float("nan")
    elif mutation == "times":
        d["time_points_s"] = [0, 1, 1]
    elif mutation == "start":
        d["time_points_s"][0] = 0.1
    elif mutation == "size":
        d["time_points_s"] = [0, 1e-10, 1]
    elif mutation == "source":
        d["bodies"][0]["heat_source_w_m3"] = [1, 2]
    elif mutation == "initial":
        d["boundaries"] = [
            dict(kind="temperature", region="xmin", temperature_k=[301] * 3)
        ]
    elif mutation == "overlap":
        d["boundaries"] = [
            dict(kind="heat_flux", region="xmin", inward_flux_w_m2=[0] * 3)
        ] * 2
    elif mutation == "temperature":
        d["boundaries"] = [
            dict(
                kind="convection",
                region="xmin",
                coefficient_w_m2k=1,
                ambient_temperature_k=[-1] * 3,
            )
        ]
    elif mutation == "unknown":
        d["boundaries"] = [
            dict(kind="heat_flux", region="none", inward_flux_w_m2=[0] * 3)
        ]
    elif mutation == "curve":
        i = d["mesh"]["tetrahedra"][0][4]
        x = list(d["mesh"]["nodes"][i])
        x[0] += 0.001
        d["mesh"]["nodes"][i] = x
    elif mutation == "partition":
        d["bodies"][0]["elements"].pop()
    elif mutation == "junction":
        d["boundaries"] = [
            dict(kind="temperature", region="ymin", temperature_k=[300] * 3)
        ]
    elif mutation == "kind":
        d["kind"] = "steady_thermal_solid"
    else:
        d["integration"] = "bdf2"
    with pytest.raises(ValidationError):
        TransientThermalCase.model_validate(d)


def test_input_and_refinement_preserve_schedule_and_mesh(case):
    c = refined_case(case, 4)
    assert c.mesh == case.mesh and c.time_points_s == [
        0,
        0.25,
        0.5,
        0.75,
        1,
        1.5,
        2,
        2.5,
        3,
    ]
    for b in case.bodies:
        b.heat_source_w_m3 = [0, 2e6, 1e6]
    c = refined_case(case, 2)
    assert c.bodies[0].heat_source_w_m3 == [0, 1e6, 2e6, 1.5e6, 1e6]
    text = transient_input_files(c)["case.sif"]
    assert '"HeatSolveVec" "HeatSolver"' in text and '"-tetra 64"' in text
    assert "BDF Order = 1" in text and "Heat Capacity = Real 1000000" not in text
    assert "Timestep Sizes(4) = 0.5 0.5 1 1" in text
    assert (
        "Exec Solver = After Timestep" in text
        and "Vtu Time Collection = Logical True" in text
    )
    assert TransientThermalStudy().recipe.segments[0].heat_source_w_m3[0] == 2e5


def test_initial_and_history_physical_temperature_refusals(case):
    with pytest.raises(Exception):
        transient_result(case, [])
    with pytest.raises(Exception):
        transient_result(case, [np.full(len(case.mesh.nodes), -1)] * 2)
    with pytest.raises(Exception):
        transient_result(case, [np.full(len(case.mesh.nodes), float("inf"))] * 2)
