import pytest
from anvil.airframe_shell_models import airframe_shell_case
from anvil.coreweave_airframe import solve
from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project


def model(config="skin_rib_spar", t=.001):
    return airframe_shell_case(configuration=config, radius_m=0, nx=2, ny=2, nz=1,
        length_m=.2, width_m=.1, origin=(0,.05,0), skin_thickness_m=t, web_thickness_m=.001,
        tip_force_n=(600,0,0)).model_dump(mode="json")


def test_coupled_skin_and_webs():
    p = decode_project(specimen())
    p.provenance = dict(producer="HELIX-reactive", design_revision="a"*64, geometry_revision="b"*64)
    raw, bindings = encode_project(p), {"skin": ["A", "B"]}
    panel = solve(raw, model("curved_skin"), bindings)
    assert panel["peak_m"] == pytest.approx(1e-5, rel=.01)
    result = solve(raw, model(), bindings)
    assert result["source"]["helix"] == p.provenance
    assert len(result["map"]["rows"]) == 4
    assert len(result["patch_energy_j"]) == 3 and min(result["patch_energy_j"].values()) > 0
    assert max(result["checks"].values()) < 1e-6
    assert result["energy_j"] < panel["energy_j"]
    assert solve(specimen(90), model(), bindings)["energy_j"] > result["energy_j"]
    with pytest.raises(ValueError, match="thickness"):
        solve(raw, model(t=.002), bindings)
    with pytest.raises(ValueError, match="Map"):
        solve(raw, model(), {"skin": ["A"]})


def test_pressure_force_transfer_and_joint_convergence():
    from oxcart_coreweave.comparison import worker
    bindings = {"skin": ["A", "B"]}
    results = []
    for nx in (2, 4):
        shell = airframe_shell_case(configuration="skin_rib_spar", radius_m=0, nx=nx, ny=4, nz=2,
            length_m=.2, width_m=.1, origin=(0,.05,0), skin_thickness_m=.001, web_thickness_m=.001,
            pressure_pa=100., tip_force_n=(0,0,0))
        r = worker(specimen(), "airframe", model=shell.model_dump(mode="json"), bindings=bindings)
        assert sum(a["force_n"][2] for a in r["reactions"].values()) == pytest.approx(2.)
        assert max(r["checks"].values()) < 1e-6
        results.append(r["peak_m"])
    assert results[1] == pytest.approx(results[0], rel=.3)
