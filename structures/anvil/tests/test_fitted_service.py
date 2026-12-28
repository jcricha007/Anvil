import pytest

pytest.importorskip("scipy")
from anvil.fitted_case import proposed_seats, source_cards
from anvil.fitted_equipment import inventory


def test_service_identity_and_attachment():
    skin, hatch = "Wing.Right.Skin", "Hatch.Avionics"
    parts = [dict(name=skin, role="skin"), dict(name=hatch, role="hatch", parent=skin)]
    plan = dict(materials={skin: dict(name="Sheet")})
    kit = dict(parts=parts, plan=plan)
    seat, = proposed_seats(kit)
    assert (seat.a, seat.b) == (hatch, skin)
    assert source_cards(kit)[hatch] == plan["materials"][skin]
    assert hatch not in plan["materials"]
    info = dict(layout_sha256="7"*64, equipment=[], excluded_cuts=[],
                service=[dict(name=hatch, skin=skin, gap_mm=.4,
                              rim=dict(axis="-Z", width_mm=4., depth_mm=.3))])
    path = dict(version=3, installation=info)
    assert inventory(path, plan, parts)["excluded_cuts"] == []
    with pytest.raises(ValueError, match="hatches"):
        inventory(path, plan, parts[:1])
    with pytest.raises(ValueError, match="version"):
        inventory(dict(path, version=2), plan, parts)
    info["service"][0].update(name="Opening.Avionics")
    assert inventory(path, plan, parts[:1])["excluded_cuts"] == []
