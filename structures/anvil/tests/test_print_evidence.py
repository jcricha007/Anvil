"""Regression checks for print identities, material frames and specimen coverage."""
from hashlib import sha256
import json

import numpy as np
import pytest

from anvil.print_coupons import compare, template
from anvil.print_measurements import observations
from anvil.print_strength import PrintRequest, deck, evaluate
from anvil.printed_cad import mesh_properties, verify_mesh
from test_print_strength import case


def test_mesh_integrals_and_same_volume_shift(case):
    values = mesh_properties(case.mesh, 6.)
    assert values["mass_kg"] == pytest.approx(1)
    assert values["cg_m"] == pytest.approx([.25]*3)
    assert np.diag(values["inertia_kg_m2"]) == pytest.approx([.075]*3)
    assert values["inertia_kg_m2"][1][2] == pytest.approx(.0125)
    case.mesh.nodes = [(x+1, y, z) for x, y, z in case.mesh.nodes]
    with pytest.raises(ValueError, match="CG differs"):
        verify_mesh(case.mesh, case.part)
    case.mesh.nodes = [(2*x, y, z) for x, y, z in case.mesh.nodes]
    with pytest.raises(ValueError, match="coordinates"):
        verify_mesh(case.mesh, case.part)


def test_repeat_scale_measurements(tmp_path, case):
    case.part["mass_kg"] = .012
    for name, mass in [("A", 9.), ("B", 11.)]:
        data = dict(format="helix-mass-1", step_sha256=case.part["sha256"],
                    specimen=name, grams=mass, scale="Synthetic")
        path = tmp_path/("mass-"+data["step_sha256"]+"-"+sha256(name.lower().encode()).hexdigest()+".json")
        path.write_text(json.dumps(data))
    report = observations(tmp_path, case.part)
    assert report["count"] == 2 and report["error_pct"] == pytest.approx(20)
    path.write_text(json.dumps(dict(data, specimen="changed")))
    with pytest.raises(ValueError, match="specimen"):
        observations(tmp_path, case.part)


def test_coupon_comparison(tmp_path, case):
    path = tmp_path/"coupons.json"
    record = template(case.card)
    record.update(source="Synthetic measurements", measurements=[
        dict(specimen="A", property="tension_mpa", axis="3", value=8.),
        dict(specimen="B", property="tension_mpa", axis="3", value=10.)])
    path.write_text(json.dumps(record))
    result = compare(case.card, path)
    assert not result["complete"] and len(result["missing"]) == 17
    assert result["properties"][0]["difference_pct"] == 0.
    assert result["properties"][0]["above_sample_minimum"]
    case.card.axis1_deg = 33
    with pytest.raises(ValueError, match="conditioning"):
        compare(case.card, path)


@pytest.mark.parametrize("change", ["duplicate", "negative", "nan", "axis", "source"])
def test_coupon_validation(tmp_path, case, change):
    path = tmp_path/"coupons.json"
    item = dict(specimen="A", property="shear_modulus_mpa", axis="13", value=400.)
    record = dict(template(case.card), source="test", measurements=[item])
    if change == "duplicate":
        record["measurements"].append(dict(item, specimen=" a "))
    elif change == "source":
        record["source"] = ""
    elif change == "axis":
        item["axis"] = "31"
    else:
        item["value"] = -1 if change == "negative" else float("nan")
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError):
        compare(case.card, path)


def test_road_orientation_affects_native_material_and_limits(case):
    # Reference tetrahedron centre is (250,250,250) mm. Registered printer
    # coordinates after yaw +90 are (-250,250,250). A bed X road is aircraft Y.
    case.part.update(mode="Slicer-derived CAD", evidence=dict(swept_roads=2, roads_mm=[
        [-250.1, 249., -250.1, 251., 250., .45, .2], [-251., 250., -249., 250., 250., .45, .2]]))
    case.part["profile"]["yaw"] = 90.
    uniform = case.stiffness()
    case.card.direction_mode = "roads"
    request = PrintRequest.model_validate(case.model_dump())
    assert request.card.direction_mode == "roads"
    assert np.allclose(request.stiffness()[0], uniform)
    assert "*ELSET, ELSET=ROAD0" in deck(request)
    stress = np.zeros((1, 4, 6))
    stress[0, 0, 1] = 30e6
    report = evaluate(request, stress)
    assert report["road_assignment"]["overlapping_centres"] == 1
    assert report["governing"]["mode"] == "1 tension"
    assert report["element_peaks"]["road_angle_deg"] == [0.]
    request.part["evidence"]["roads_mm"].reverse()
    assert evaluate(request, stress)["governing"]["mode"] == "1 tension"
    request.part["evidence"]["roads_mm"].pop(0)
    request.part["evidence"]["swept_roads"] = 1
    assert not np.allclose(request.stiffness()[0], uniform)
    assert evaluate(request, stress)["governing"]["mode"] == "2 tension"
    request.part["profile"]["yaw"] = 0.
    with pytest.raises(ValueError, match="outside"):
        deck(request)


def test_missing_road_field_never_uses_uniform_material(case):
    assert "direction_mode" not in case.card.model_dump()
    case.card.direction_mode = "roads"
    with pytest.raises(ValueError, match="sliced"):
        deck(case)
