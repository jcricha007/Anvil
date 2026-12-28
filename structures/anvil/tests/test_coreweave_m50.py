import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.sandwich_design import layout


def sandwich():
    p = decode_project(specimen())
    p.layups["A"]["core"] = dict(after_ply=2, thickness_mm=10,
        material=dict(id="core", revision="1", source="fixture", density_kg_m3=100))
    return encode_project(p)


def test_gap_volume_and_mass():
    raw = sandwich()
    r = layout(raw, "A", 0, 0, 800, [])
    assert r["gap_total_g"] == pytest.approx(10)
    insert = [50, 25, 8, 5, 2, 2700]
    r = layout(raw, "A", 5, 4, 800, [insert])
    assert sum(r["volumes_mm3"].values()) == pytest.approx(100000)
    assert r["volumes_mm3"]["closeout"] == pytest.approx(100000-10*(190*40-4*230+64/3))
    assert r["gap_total_g"] > r["uniform_core_g"]
    for rows in ([insert, insert], [[4, 25, 8, 5, 2, 2700]], [[50, 25, 4, 5, 2, 2700]]):
        with pytest.raises(ValueError):
            layout(raw, "A", 5, 4, 800, rows)
