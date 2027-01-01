"""Face integration checks with independent force, moment and work targets."""
import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("gmsh")
from anvil import wing_fixture, wing_reference, wing_faces
from anvil.fitted_study import study


@pytest.fixture(scope="module")
def kit(tmp_path_factory):
    path = tmp_path_factory.mktemp("faces")/"kit"
    return path, wing_fixture.kit(path)


@pytest.mark.parametrize("order", ["C3D4", "C3D10"])
def test_face_load_on_both_orders(kit, tmp_path, order):
    root, pin = kit
    cfg = wing_reference.reference(pin, "shear", order, 1)
    cfg["face_patches"] = wing_faces.patches(6)
    view = wing_reference.solve(root, tmp_path, cfg)
    assert wing_reference.replay(view["root"])["energy_j"] > 0.
    assert view["report"]["reaction"]["moment_nm"] == pytest.approx([-.013, 0., 0.], abs=1.e-9)
    _, op, k = view["operators"]
    # Translation and any rigid-body rotation cause no relative displacement.
    assert np.max(abs(op@view["x"])) < 1.e-12
    assert np.max(abs(op@np.ones(len(view["x"])))) < 1.e-12
    for group in view["preview"]["data"]["audit"]["connectors"]:
        name = group["label"]
        sl = slice(group["first"], group["first"]+group["count"])
        assert k[sl].sum() == pytest.approx({"Skin|Root": 16.e6, "Spar|Root #1": 10.e6,
                                            "Skin|Spar": 24.e6, "Rib|Skin": 16.e6}[name])
        if name == "Spar|Root #1":
            xyz = view["x"].copy()
            for member in view["preview"]["data"]["bodies"]:
                if member["name"] != "Spar":
                    xyz[member["start"]:member["end"]] = 0.
            # Uniform annular area average of squared distance equals (ri²+ro²)/2.
            assert k[sl]@np.sum((op[sl]@xyz)**2, axis=1) == pytest.approx(10.e6*(.5**2+.95**2)*.5e-6)
    assert study(view["root"])["report"] == view["report"]
    # Affine extension in Y, with free Poisson contraction, gives exactly 70 kPa.
    motion = view["x"]*np.array([-.3, 1., -.3])*1.e-6
    for member, area in (("Skin", 16.), ("Spar", 8.)):
        r = wing_faces.section(dict(view, u=motion), member)
        assert r["area_mm2"] == pytest.approx(area)
        assert r["force_n"] == pytest.approx([0., area*.07, 0.], abs=1.e-11)
        assert r["max_abs_linearized_pa"] == pytest.approx(70000.)


@pytest.mark.parametrize("change", ["normal", "shift", "area", "radius", "label", "mixed"])
def test_unmatched_patch_rejected(kit, tmp_path, change):
    root, pin = kit
    cfg = wing_reference.reference(pin, "shear", "C3D4", 1)
    patches = cfg["face_patches"] = wing_faces.patches(3)
    if change == "normal":
        patches["Skin|Root"]["normal_a"] = "+Y"
    if change == "shift":
        patches["Skin|Root"]["centre_mm"][0] = 2.
    if change == "area":
        patches["Skin|Root"]["rectangle_mm"][0] = 7.
    if change == "radius":
        patches["Spar|Root #1"]["radii_mm"][0] = .4
    if change == "label":
        patches["wrong"] = patches.pop("Skin|Root")
    if change == "mixed":
        cfg["distributed_bond"] = True
    with pytest.raises(ValueError, match="face|footprint|area|radius|centre"):
        wing_reference.solve(root, tmp_path, cfg)
