"""Heat capacity, contact transfer and constrained uniform expansion."""
import numpy as np
import pytest

pytest.importorskip("scipy")
from scipy import sparse
from anvil.fitted_heat import Case, _temperatures, run as solve
from anvil.fitted_report import layers
from test_fitted_program import solved, run
from test_layer_moments import quadratic


def inputs(**kw):
    base = dict(reference_k=300., sink_k={"B": 300.}, heat_w={"A": 1.},
                conductance_w_k={"A|B": 2.}, steps=0, step_s=.1,
                properties={n: dict(material="test", source="synthetic r1", conductivity_w_mk=20.,
                                    heat_capacity_j_kgk=1000., expansion_per_k=1.e-5) for n in "AB"})
    return dict(base, **kw)


def test_two_node_transient():
    case = Case.model_validate(inputs(step_s=1., steps=2))
    rows = list(_temperatures(sparse.csr_matrix([[2., -2.], [-2., 2.]]), sparse.diags([1., 2.]),
                              np.array([0., 4.]), np.array([300., 0.]), case))
    assert [r["max_k"] for t, r in rows] == pytest.approx([301., 301.5])
    assert [r["stored_w"] for t, r in rows] == pytest.approx([2., 1.])
    assert [r["rejected_w"] for t, r in rows] == pytest.approx([2., 3.])


@pytest.mark.parametrize("order", [4, 10])
def test_restrained_expansion(request, order):
    kw = inputs(sink_k={"B": 320.}, heat_w={})
    r = (run(request.getfixturevalue("solved"), "thermal", **kw) if order == 4
         else solve(request.getfixturevalue("quadratic"), kw, lambda _: None))
    assert r["history"][0]["min_k"] == pytest.approx(320.)
    assert r["history"][0]["max_k"] == pytest.approx(320.)
    b = r["final_members"]["B"]
    assert b["min_principal_pa"] == pytest.approx(-2.e5)
    assert b["max_principal_pa"] == pytest.approx(-2.e5)
    assert b["peak_vm_pa"] == pytest.approx(0., abs=1.e-6)
    assert b["motion_mm"] == 0.
    assert r["final_members"]["A"]["motion_mm"] > 0.
    assert len(layers(dict(study="thermal", results=r))) == 3


@pytest.mark.parametrize("steps", [0, 4])
def test_energy_closure(quadratic, steps):
    r = solve(quadratic, inputs(steps=steps), lambda _: None)
    assert r["history"][0]["max_k"] > 300.
    assert r["history"][-1]["stored_w"] >= 0.
    for row in r["history"]:
        assert row["input_w"] == pytest.approx(1.)
        assert row["rejected_w"]+row["stored_w"] == pytest.approx(1.)
    if steps:
        assert r["history"][0]["stored_w"] > r["history"][-1]["stored_w"]
    else:
        assert r["history"][0]["rejected_w"] == pytest.approx(1.)


def test_joint_conductance_is_independent(solved):
    high = run(solved, "thermal", **inputs())
    low = run(solved, "thermal", **inputs(conductance_w_k={"A|B": 1.}))
    assert low["history"][0]["max_k"] > high["history"][0]["max_k"]
    # The analytic jump is the weighted contact average, independent of bulk gradients.
    for r, jump in ((high, .5), (low, 1.)):
        joint = r["final_joints"]["A|B"]
        assert joint["a_to_b_w"] == pytest.approx(1.)
        assert joint["weighted_jump_k"] == pytest.approx(jump)


def test_isothermal_reference(quadratic):
    r = solve(quadratic, inputs(heat_w={}), lambda _: None)
    assert r["governing"]["peak_vm_pa"] == 0.
    assert r["final_joints"]["A|B"]["a_to_b_w"] == 0.


@pytest.mark.parametrize("kw", [dict(conductance_w_k={}), dict(heat_w={"ghost": 10.}),
                                 dict(sink_k={}), dict(step_s=0.), dict(sink_k={"B": -1.}),
                                 dict(steps=241), dict(conductance_w_k={"A|B": 0.})])
def test_incomplete_cases(solved, kw):
    with pytest.raises(ValueError):
        run(solved, "thermal", **inputs(**kw))


def test_stale_material(quadratic):
    kw = inputs()
    kw["properties"]["A"]["material"] = "other"
    with pytest.raises(ValueError, match="material"):
        solve(quadratic, kw, lambda _: None)
