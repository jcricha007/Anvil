"""Independent thermal checks and rejection of incomplete surface and property data."""
import os
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("scipy")
from anvil import fitted_environment as env, fitted_thermal_check as check
from anvil.fitted_report import layers
from test_fitted_program import solved, run
from test_fitted_heat import inputs


@pytest.mark.parametrize("order", [4, 10])
def test_film_analytic(order):
    view = check.slab(order)
    cfg = env.Environment.model_validate(check.inputs())
    t, _, faces, row = next(env.solve(view, cfg, print))
    assert t == pytest.approx(310.+1000*view["x"][:, 0])
    assert [f["convection_w"] for f in faces] == pytest.approx([2., -2.])
    assert abs(row["closure_w"]) < 1.e-9


def test_radiation_balance_and_derivative():
    view = check.slab(10)
    cfg = check.inputs()
    cfg["surfaces"] = [dict(cfg["surfaces"][0], film_w_m2k=0., emissivity=.8)]
    conditions = env.surfaces(view, env.Environment.model_validate(cfg))
    t = np.full(len(view["x"]), 400.)
    h, flux, rows = env.exchange(conditions, t)
    assert flux.sum() == pytest.approx(.8*5.670374419e-8*.0001*(400**4-300**4))
    assert rows[0]["radiation_w"] == pytest.approx(flux.sum())
    delta = np.linspace(0., .001, len(t))
    change = (env.exchange(conditions, t+delta)[1]-env.exchange(conditions, t-delta)[1])/2
    np.testing.assert_allclose(change, h@delta, atol=1.e-14)
    final = next(env.solve(view, env.Environment.model_validate(dict(cfg, reference_k=400.)), print))[0]
    assert final == pytest.approx(300.)


def test_integrated_capacity_and_expansion():
    table = [[280., 20., 800., 1.e-5], [300., 25., 900., 2.e-5], [340., 30., 950., 3.e-5]]
    assert env.integral(table, 320., 2) == pytest.approx(20*850.+20*912.5)
    assert env.integral(table, 320., 3) == pytest.approx(20*1.5e-5+20*2.25e-5)
    with pytest.raises(ValueError, match="Extrapolation"):
        env.integral(table, np.array([270.]), 2)


def test_recover_transient_thermal_stress(solved):
    kw = inputs(steps=3, surfaces=[dict(member="A", normal="-X", position_mm=0., ambient_k=290.,
                                      film_w_m2k=100., emissivity=.8)],
                curves={"A": [[270., 10., 800., 1.e-5], [340., 40., 900., 2.e-5]]})
    r = run(solved, "environment", **kw)
    for row in r["history"]:
        assert abs(row["closure_w"]) < 1.e-8
        assert row["radiation_w"] > 0 and row["convection_w"] > 0
    assert r["final_members"]["A"]["motion_mm"] > 0.
    assert len(layers(dict(study="environment", results=r))) == 3


@pytest.mark.parametrize("change", ["plane", "duplicate", "negative", "range", "overlap", "order"])
def test_bad_surface_table(change):
    kw = check.inputs()
    face = kw["surfaces"][0]
    if change == "plane":
        face["normal"] = "+Y"
    if change == "duplicate":
        kw["surfaces"].append(face)
    if change == "negative":
        face["emissivity"] = -1.
    if change == "range":
        kw["curves"] = {"Slab": [[299., 20., 1., 0.], [301., 20., 1., 0.]]}
    if change == "overlap":
        kw["sink_k"] = {"Slab": 300.}
    if change == "order":
        kw["curves"] = {"Slab": [[301., 20., 1., 0.], [299., 20., 1., 0.]]}
    with pytest.raises(ValueError):
        next(env.solve(check.slab(4), env.Environment.model_validate(kw), print))


@pytest.mark.skipif(not os.getenv("ANVIL_CALCULIX_EXECUTABLE"), reason="select CalculiX 2.23")
def test_calculix_field():
    assert check.ccx(os.environ["ANVIL_CALCULIX_EXECUTABLE"])["max_error_k"] < .001


@pytest.mark.skipif(not os.getenv("ANVIL_ELMER_EXECUTABLE"), reason="select ElmerSolver 26.2")
def test_elmer_field(tmp_path):
    assert check.elmer(os.environ["ANVIL_ELMER_EXECUTABLE"], tmp_path)["max_error_k"] < .001


@pytest.mark.skipif(os.getenv("ANVIL_GMSH_TEST") != "1", reason="requires the Gmsh 4.15.2 mesher")
def test_elmer_inputs_and_slab_identity(tmp_path):
    from anvil.thermal_solids import SolidThermalCase
    from anvil.io import case_digest
    info = check.export_elmer(tmp_path)
    root = Path(info["directory"])
    assert not info["native_solver_executed"] and info["status"] == "export_only"
    case = SolidThermalCase.model_validate_json((root/"request.json").read_bytes())
    assert info["case_sha256"] == case_digest(case)
    assert info["nodes"] == len(case.mesh.nodes) > 8
    assert info["elements"] == len(case.mesh.tetrahedra) > 6
    deck = (root/"native"/"case.sif").read_text(encoding="ascii")
    assert "Heat Conductivity = Real 20\n" in deck
    assert deck.count("Heat Transfer Coefficient = Real 2000\n") == 2
    for value in (300, 330):
        assert f"External Temperature = Real {value}\n" in deck
    with pytest.raises(ValueError, match="complete"):
        check.read_elmer(root)
    exact = 310.+1000.*np.asarray(case.mesh.nodes)[:, 0]
    assert check.elmer_field(case, exact)["max_error_k"] == 0.
    with pytest.raises(ValueError, match="temperature error"):
        check.elmer_field(case, exact+.002)
    with pytest.raises(ValueError, match="Invalid reference"):
        check.elmer_field(case, exact[:-1])
    case.bodies[0].conductivity_w_mk = 22.
    with pytest.raises(ValueError, match="properties"):
        check.elmer_field(case, exact)


def test_composite_elmer_replay():
    archive = Path(__file__).parent/"fixtures"/"thermal_solid_native"/"composite"
    result = check.composite(archive)
    assert not result["fresh_elmer_run"]
    assert result["nodes"] == 439 and result["elements"] == 194
    assert max(result["max_error_k"].values()) < 1.e-6
    for powers in result["heat_into_members_w"].values():
        assert powers == pytest.approx([-80./11., 80./11.], abs=1.e-7)
    with pytest.raises(ValueError, match="provenance"):
        check.read_elmer(archive)
