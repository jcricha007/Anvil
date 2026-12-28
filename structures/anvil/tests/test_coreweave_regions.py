import pytest

from anvil.coreweave_verification import specimen
from oxcart_coreweave.geometry_project import decode_project, encode_project
from oxcart_coreweave.ply_regions import plan, read_plan, save_new, suggest


def test_reopen_edit_and_refuse_stale(tmp_path):
    raw = specimen()
    first = plan(raw)
    assert len(first["regions"]) == 4
    assert first["seams"][0]["pairs"] == [[1, 1], [2, 2], [3, 3], [4, 4]]
    edited = plan(raw, [[[1, 1], [4, 4]]])
    assert len(edited["regions"]) == 6
    path = tmp_path/"review.cwplies"
    save_new(path, edited)
    assert read_plan(raw, path) == edited
    with pytest.raises(FileExistsError):
        save_new(path, edited)
    with pytest.raises(ValueError, match="changed"):
        read_plan(specimen(90), path)
    edited["regions"].clear()
    path.unlink()
    save_new(path, edited)
    with pytest.raises(ValueError, match="reproduce"):
        read_plan(raw, path)


def test_physical_orientation_and_crossing():
    assert len(plan(specimen(90))["regions"]) == 8
    assert len(plan(specimen(180))["regions"]) == 4
    assert suggest(["a", "b", "c"], ["a", "c"]) == [[1, 1], [3, 2]]
    with pytest.raises(ValueError, match="direction"):
        plan(specimen(90), [[[1, 1]]])
    with pytest.raises(ValueError, match="crossing"):
        plan(specimen(), [[[1, 2], [2, 1]]])
    project = decode_project(specimen())
    project.frames.pop("A")
    with pytest.raises(ValueError, match="frame"):
        plan(encode_project(project))
