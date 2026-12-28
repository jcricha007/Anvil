import pytest
from anvil.coreweave_analysis import save
from anvil.coreweave_failure import interaction, envelope
from anvil.coreweave_verification import specimen, request
from anvil.strength_models import PLANE_KEYS
from oxcart_coreweave.geometry_project import decode_project


def test_signed_intercepts_and_shear():
    limits = dict(zip(PLANE_KEYS, [200, 120, 30, 60, 15]))
    for load in [(200, 0, 0), (-120, 0, 0), (0, 30, 0), (0, -60, 0), (0, 0, -15)]:
        assert interaction(load, limits, -.4) == pytest.approx((1, 1))
    assert interaction((0, 0, 0), limits, 0) == (0, 0)
    assert interaction((0, 0, 30), limits, 0) == (4, 2)
    with pytest.raises(ValueError):
        interaction((1, 1, 0), limits, 1)


def test_envelope_both_faces(tmp_path):
    raw = specimen()
    folders = [tmp_path/"plus", tmp_path/"minus"]
    for path, sign in zip(folders, [1, -1]):
        result = save(raw, request(sign), path)
    key = next(iter(result["map"]["materials"]["A"].values()))
    cards = {key: dict(kind="orthotropic_plane_stress", material_sha256=key, source="fixture",
             revision="1", environment=dict(temperature_k=300, condition="test"), units="Pa",
             qualification="unqualified", qualification_basis="fixture", values_pa=dict.fromkeys(PLANE_KEYS, 5e6))}
    report = envelope(raw, folders, cards, {key: -.2}, 1)
    assert len(report["zones"]) == 4
    row = report["governing"]
    assert row["utilization"] > 0
    assert row["ply_id"] == decode_project(raw).identities[row["zone"]]["plies"][row["ply"]-1]
    with pytest.raises(ValueError):
        envelope(raw, folders, {}, {}, 1)
