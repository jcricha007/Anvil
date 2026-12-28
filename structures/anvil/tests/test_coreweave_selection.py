from copy import deepcopy

import pytest

from anvil.coreweave_analysis import compare, receipt, save
from anvil.coreweave_batch import publish_index
from anvil.coreweave_verification import specimen, request
from oxcart_coreweave.analysis_study import Study
from oxcart_coreweave.panel_study import publish_selection


def test_duplicate_case_and_inactive_collision(tmp_path):
    study = Study(tmp_path / "a.cwstudy")
    for name, sign in [("a", 1), ("b", 0)]:
        path = tmp_path / name
        save(specimen(), request(sign), path)
        study.add(path, receipt(path), name)
    study.save()
    before = study.original
    with pytest.raises(ValueError, match="Duplicate"):
        study.add(path, receipt(path), "duplicate")
    case = next(iter(study.data["cases"]))
    key = study.add(path, receipt(path), "inactive", case)
    with pytest.raises(ValueError, match="Duplicate"):
        study.choose(key)
    assert study.path.read_bytes() == before
    assert study.data["cases"][case]["selected"] != key
    report = compare([tmp_path / "a", path])
    assert "Inspection only" in report[0]["comparison"] and "pressure" in report[0]["comparison"]
    assert "Matched" in compare([path, path])[0]["comparison"]


def test_refused_selection_is_transactional(tmp_path, monkeypatch):
    study = Study(tmp_path/"index.cwstudy")
    study.save()
    draft = deepcopy(study)
    draft.data["parent"] = "new"

    def reject(*args, **kwargs):
        assert kwargs["check_study"]
        raise ValueError("Incompatible")

    monkeypatch.setattr("oxcart_coreweave.panel_study.run", reject)
    with pytest.raises(ValueError, match="Incompatible"):
        publish_selection(None, None, draft)
    assert study.path.read_bytes() == study.original
    assert not list(tmp_path.glob("*.pending"))


def test_publication_never_overwrites(tmp_path):
    new, old = tmp_path/"pending", tmp_path/"index"
    new.write_bytes(b"new")
    old.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        publish_index(new, old)
    assert old.read_bytes() == b"old"
    assert new.read_bytes() == b"new"
