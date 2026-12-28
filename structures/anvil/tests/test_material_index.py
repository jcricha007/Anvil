from hashlib import sha256
import json
from pathlib import Path

import pytest

from anvil.material_index import main, read_material_index, review_materials


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "structural-project.json"


def _catalog():
    return {"schema_version": 1, "cards": [{
        "id": "fixture-card", "label": "Al reference", "condition": "Synthetic test only",
        "source": {"reference": "test fixture", "revision": "1", "locator": "left body"},
        "properties": {"young_modulus_pa": 70e9, "poisson_ratio": 0, "density_kg_m3": 1234},
    }]}


def _bytes(catalog=None):
    return json.dumps(catalog if catalog is not None else _catalog()).encode()


def test_project_inventory_has_values_without_guessing_sources_or_density():
    source = EXAMPLE.read_bytes()
    report = review_materials(source, catalog_bytes=_bytes())
    assert report["project_sha256"] == sha256(source).hexdigest()
    left, right = report["bodies"]
    assert left["saved_properties"] == {"young_modulus_pa": 70e9, "poisson_ratio": 0}
    assert right["saved_properties"]["young_modulus_pa"] == 210e9
    assert left["comparison"] == "not_requested"
    assert all(row["saved_provenance"] == "not_recorded" and
               row["density_in_static_project"] == "not_stored" for row in report["bodies"])


def test_explicit_comparison_keeps_provenance_unknown_even_when_equal():
    report = review_materials(EXAMPLE.read_bytes(), catalog_bytes=_bytes(),
                              assignments={"left": "fixture-card", "right": "fixture-card"})
    left, right = report["bodies"]
    assert left["comparison"] == "equal_recorded_values"
    assert left["saved_provenance"] == "not_recorded"
    assert left["reference_card"]["properties"]["density_kg_m3"] == 1234
    assert right["comparison"] == "different"
    assert right["different_properties"] == ["young_modulus_pa"]
    assert report["reference_source_verification"] == "not_performed"
    assert report["engineering_qualification"] == "not_assessed"


@pytest.mark.parametrize("field,value", [("young_modulus_pa", True), ("density_kg_m3", -1),
                                          ("poisson_ratio", 0.5), ("young_modulus_pa", float("inf"))])
def test_invalid_scalars_refused(field, value):
    item = _catalog()
    item["cards"][0]["properties"][field] = value
    with pytest.raises(ValueError):
        read_material_index(_bytes(item))


def test_duplicate_card_and_missing_source_refused():
    item = _catalog()
    item["cards"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        read_material_index(_bytes(item))
    item = _catalog()
    del item["cards"][0]["source"]["locator"]
    with pytest.raises(ValueError, match="missing"):
        read_material_index(_bytes(item))


def test_cli_reports_diff_and_never_edits_input(tmp_path, capsys):
    project = tmp_path / "project.json"
    catalog = tmp_path / "index.json"
    project.write_bytes(EXAMPLE.read_bytes())
    catalog.write_bytes(_bytes())
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    args = [str(project), "--catalog", str(catalog)]
    assert main([*args, "--map", "right=fixture-card"]) == 1
    assert json.loads(capsys.readouterr().out)["bodies"][1]["comparison"] == "different"
    assert main([*args, "--map", "unknown=fixture-card"]) == 2
    assert "body not in the project" in capsys.readouterr().err
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before
