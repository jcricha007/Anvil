"""Print cards and unaveraged directional limits, independent of printer software."""
from pathlib import Path

import numpy as np
import pytest

from anvil.calculix import read_native_solid
from anvil.print_strength import (PrintCard, PrintRequest, axes, card_template,
                                  deck, evaluate, result, stress_map)
from anvil.solids import SolidCase, elasticity

ROOT = Path(__file__).parent/"fixtures/solid_native"


@pytest.fixture
def case():
    base = SolidCase.model_validate_json((ROOT/"request.json").read_text())
    row = dict(sha256="a"*64, volume_mm3=1000.,
               profile=dict(roll=0., pitch=0., yaw=0., density=1240.))
    from anvil.printed_cad import mesh_properties
    props = mesh_properties(base.mesh, 1240.)
    v = props["volume_m3"]
    row.update(volume_mm3=v*1e9, cg_m=props["cg_m"])
    base.mesh.provenance.update(cad_sha256=row["sha256"], geometry={"step_units": "mm"},
                                cad_volume_m3=v, mesh_volume_m3=v)
    card = dict(card_template(row), evidence="Synthetic test only", conditions="Software fixture",
                axis1_deg=0., young_mpa=[2000, 1600, 800], poisson=[.3, .2, .15],
                shear_modulus_mpa=[700, 400, 300], tension_mpa=[30, 25, 9],
                compression_mpa=[50, 40, 35], shear_limit_mpa=[16, 8, 6])
    return PrintRequest(base=base, part=row, card=card)


@pytest.mark.parametrize("props", [
    {"young_mpa": [1, 0, 2]}, {"poisson": [2, 2, 2]}, {"evidence": " "},
    {"axis1_deg": float("nan")}, {"shear_limit_mpa": [1, 2, True]},
    {"conditions": ""}, {"tension_mpa": [20, 30]}, {"step_sha256": "b"*64},
])
def test_reject_incomplete_unstable_or_stale_cards(case, props):
    data = case.model_dump()
    data["card"].update(props)
    with pytest.raises(ValueError):
        PrintRequest.model_validate(data)


def test_blank_template_and_changed_mesh(case):
    with pytest.raises(ValueError):
        PrintCard.model_validate(card_template(case.part))
    case.mesh.provenance["cad_sha256"] = "c"*64
    with pytest.raises(ValueError, match="identity"):
        PrintRequest.model_validate(case.model_dump())


def test_rotation_and_orthotropy(case):
    case.part["profile"].update(roll=90., pitch=0., yaw=30.)
    case.card.axis1_deg = 30.
    assert np.allclose(case.frame, [[1,0,0],[0,0,-1],[0,1,0]])
    assert np.allclose(case.stiffness().diagonal()[3:]/1e6, [400,300,700])
    text = deck(case)
    assert "TYPE=ANISO" in text and "ISOTROPIC" not in text
    frame = axes(dict(roll=20, pitch=-35, yaw=63), 30.)
    sigma = np.array([[2., 4., 6.], [4., 1., 5.], [6., 5., 3.]])
    local = frame @ sigma @ frame.T
    assert stress_map(frame) @ [2, 1, 3, 4, 5, 6] == pytest.approx(
        local[[0,1,2,0,1,2],[0,1,2,1,2,0]])


def test_isotropic_limit_replays_native_fixture(case):
    m = case.base.material
    e, nu = m.young_modulus_pa/1e6, m.poisson_ratio
    case.card = PrintCard(**dict(case.card.model_dump(), young_mpa=[e]*3, poisson=[nu]*3,
                                shear_modulus_mpa=[e/(2*(1+nu))]*3, axis1_deg=21.))
    case.part["profile"].update(roll=27., pitch=-42., yaw=31.)
    assert np.allclose(case.stiffness(), elasticity(m))
    raw = read_native_solid(case, ROOT/"native")
    assert result(case, raw)["passed"]
    case.card.young_mpa = (e/2, e, e)
    assert not result(case, raw)["passed"]


def test_signed_limits_across_layers_and_sliding(case):
    s = np.zeros((len(case.mesh.tetrahedra), 4, 6))
    s[0, 0, 2] = -28.e6
    s[0, 1, 2] = 18.e6
    s[0, 2, 4] = -9.e6
    s[0, 3, 5] = 10.e6
    data = evaluate(case, s)
    assert data["limit_exceeded"] and data["interlayer"]["mode"] == "3 opening"
    assert data["governing"]["reserve_factor"] == .5
    assert data["governing"]["point"] == 2
    assert data["modes"]["3 compression"]["utilization"] == pytest.approx(.8)
    assert data["modes"]["13 sliding"]["utilization"] == 1.25
    assert data["modes"]["23 sliding"]["utilization"] == 1.5
    assert data["element_peaks"]["interlayer_utilization"][0] == 2
    assert data["modes"]["1 tension"]["reserve_factor"] is None
    case.part["profile"]["pitch"] = 90.
    s.fill(0.)
    s[0, 0, 0] = 18.e6
    assert evaluate(case, s)["interlayer"]["utilization"] == pytest.approx(2.)


def test_zero_no_spurious_failure_or_infinite_reserve(case):
    s = np.zeros((len(case.mesh.tetrahedra), 4, 6))
    assert evaluate(case, s)["interlayer"]["mode"] is None
    with pytest.raises(ValueError, match="four"):
        evaluate(case, s[:, :2])
