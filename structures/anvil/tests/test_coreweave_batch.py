import pytest
from anvil.coreweave_batch import rerun, pairing
from anvil.coreweave_verification import example, specimen
from oxcart_coreweave.analysis_study import Study
from oxcart_coreweave.workspace_cases import selected


def test_cancel_retry_and_undo(tmp_path):
    source = example(tmp_path/"base", 0)
    original = source.read_bytes()
    target = tmp_path/"revision"
    def stop(i,n):
        if i == 2:
            raise InterruptedError
    with pytest.raises(InterruptedError):
        rerun(source, specimen(90), target, checkpoint=stop)
    assert source.read_bytes() == original and not (target/"revision.cwstudy").exists()
    with pytest.raises(ValueError, match="same inputs"):
        rerun(source, specimen(), target)
    revision = rerun(source, specimen(90), target)
    study = Study(revision)
    next(iter(study.data["cases"].values()))["name"] = "renamed"
    study.save()
    assert all(k == v for k,v in pairing(revision,source).items())
    restored = rerun(revision, specimen(), tmp_path/"undo")
    assert selected(source)[0].report == selected(restored)[0].report
    with pytest.raises(ValueError, match="changed"):
        rerun(source, specimen(), tmp_path/"new", expected="old")
    assert source.read_bytes() == original


def test_explicit_pairs(tmp_path):
    a = example(tmp_path/"a",0)
    b = example(tmp_path/"b",90)
    with pytest.raises(ValueError,match="Confirm"):
        pairing(a,b)
    assert len(pairing(a,b,by_name=True)) == 3
