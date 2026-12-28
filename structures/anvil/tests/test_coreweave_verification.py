import pytest
from anvil.coreweave_verification import generate, assess
from oxcart_coreweave.workspace_cases import selected, differences


def test_independent_reference(tmp_path):
    root = tmp_path/"example"
    data = generate(tmp_path/"unused"/".."/"example")
    assert data["verified"], data
    assert data["beam"] == pytest.approx([-.0002, 675000.])
    assert len({tuple(m["peak_m"]) for m in data["meshes"]}) == 3
    a, cases, _ = selected(root/"revision"/"panel.cwstudy")
    b, _, _ = selected(root/"baseline"/"panel.cwstudy")
    assert set(cases) == {"uniform", "rising", "falling"}
    assert any(differences(a,b)[0])
    meshes = data["meshes"]
    for item, key, value in [(meshes[0]["checks"], "energy", 1e-4),
                             (meshes[1], "tip_m", -.00021),
                             (meshes[2], "stress_pa", -675000.)]:
        original = item[key]
        item[key] = value
        assert not assess(meshes)["verified"]
        item[key] = original
    with pytest.raises(FileExistsError):
        generate(root)
