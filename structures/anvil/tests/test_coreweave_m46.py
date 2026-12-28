import pytest
from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project
from oxcart_coreweave.ply_regions import plan
from oxcart_coreweave.surface_tools import cut, field, grow


def test_cut_conforms_and_preserves_schedule():
    raw = specimen()
    after = cut(raw, "A", "C", [1, 0, 75])
    p = decode_project(after)
    assert grow(p.preview, {1}, 0) == {1, 2, 3}
    assert p.layups["A"] == p.layups["C"] and p.identities["C"] != p.identities["A"]
    assert len(plan(after)["seams"]) == 3
    assert len(field(after, "C", 3, [1, 0, 0])["samples"]) == 3


@pytest.mark.parametrize("line", [[1, 0, 250], [0, 0, 2], [1, 0, float("nan")]])
def test_invalid_line(line):
    with pytest.raises(ValueError):
        cut(specimen(), "A", "C", line)
