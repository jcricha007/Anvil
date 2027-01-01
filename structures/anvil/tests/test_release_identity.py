import json
import pytest
from anvil import release


def test_staged_tree(tmp_path):
    src = tmp_path/"structures/anvil/src/anvil"
    src.mkdir(parents=True)
    (src/"__init__.py").write_text('__version__ = "0.41.0"')
    for f in ("run_anvil.py", "LICENSE", "structures/anvil/THIRD_PARTY_NOTICES.md"):
        (tmp_path/f).write_text("fixture")
    (tmp_path/release.NAME).write_text(json.dumps(release.manifest(tmp_path)))
    assert release.verify(tmp_path)["release"] == "0.41.0"
    (src/"extra.py").write_text("")
    with pytest.raises(ValueError):
        release.verify(tmp_path)
