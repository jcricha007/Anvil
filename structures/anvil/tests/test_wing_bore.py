"""Exercise the drilled fit on installed STEP solids, including independent replay."""
import os
import pytest

pytest.importorskip("scipy")
from anvil import wing_bore, wing_fixture, wing_faces
from anvil.fitted_case import Setup, digest
from anvil.fitted_study import study


def test_fit_validation():
    base = wing_bore.EXAMPLE.model_dump()
    for key, value in (("source", " "), ("hole_mm", 2.), ("depth_mm", 0.),
                       ("pin_mm", 1.01), ("pin_mm", .2), ("fastener_n_m", float("nan"))):
        with pytest.raises(ValueError):
            wing_bore.Fit.model_validate({**base, key: value})
    cfg = dict(supports=[dict(part="Root")], reviewed_step_sha256="c"*64,
               distributed_bearing=True, face_patches=wing_faces.patches(4))
    with pytest.raises(ValueError, match="finite faces"):
        Setup.model_validate(cfg)
    del cfg["face_patches"]["Spar|Root #1"]
    Setup.model_validate(cfg)


@pytest.mark.skipif(os.getenv("ANVIL_GMSH_TEST") != "1", reason="requires a native Gmsh installation")
def test_real_drill_and_contact(tmp_path):
    pytest.importorskip("gmsh")
    fit = wing_bore.EXAMPLE
    root = tmp_path/"drill"
    report = wing_bore.run(root, fit, order="C3D4")
    data = report["data"]
    assert digest(data) == report["sha256"]
    assert data["strength"] == "unqualified"
    assert len({v["preview_sha256"] for v in data["levels"]}) == 3
    for row in data["levels"]:
        assert row["contact"]["force_error"] < 1.e-6
        assert row["contact"]["moment_error"] < 1.e-6
        assert min(row["wall_coverage"].values()) > .9
        for side in row["contact"]["fasteners"][0]["members"].values():
            assert 0. < side["active_area_fraction"] < 1.
        assert set(row["sites"]) == {"bilateral", "contact"}
    last = data["levels"][-1]
    restored = study(root/last["directory"], include_operators=True)
    assert restored["preview"]["sha256"] == last["preview_sha256"]
    assert restored["operators"][1].bolts[0].clearance_mm == 0.
    changed = wing_bore.Fit.model_validate(dict(fit.model_dump(), pin_mm=.9999))
    other = tmp_path/"other"
    other.mkdir()
    pin = wing_fixture.kit(other/"kit", bore=changed)
    assert pin != data["step_sha256"]
    extra = wing_bore.level(other, changed, pin, "shear", "C3D4", .4)
    assert extra["contact"]["fasteners"][0]["clearance_mm"] == pytest.approx(.00005)
