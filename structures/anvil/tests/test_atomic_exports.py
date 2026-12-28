"""The platform primitive must retain complete-file and no-clobber semantics."""
import os
import pytest
from anvil.atomic_exports import publish_exclusive


def test_complete_file_and_existing_output(tmp_path):
    stage, target = tmp_path/'stage', tmp_path/'output'
    data = b'completed export\n'*8192
    stage.write_bytes(data)
    publish_exclusive(stage, target)
    assert target.read_bytes() == data
    stage.unlink(missing_ok=True)
    stage.write_bytes(b'new export')
    with pytest.raises(FileExistsError):
        publish_exclusive(stage, target)
    assert target.read_bytes() == data
    assert stage.read_bytes() == b'new export'


def test_missing_stage_never_publishes(tmp_path):
    with pytest.raises(FileNotFoundError):
        publish_exclusive(tmp_path/'missing', tmp_path/'output')
    assert not (tmp_path/'output').exists()


@pytest.mark.skipif(os.name != 'nt', reason='Windows rename publication')
def test_windows_does_not_require_hard_links(tmp_path, monkeypatch):
    def denied(*args, **kwargs): raise PermissionError('managed folder denies hard links')
    monkeypatch.setattr(os, 'link', denied)
    stage = tmp_path/'stage'; stage.write_bytes(b'complete')
    publish_exclusive(stage, tmp_path/'output')
    assert (tmp_path/'output').read_bytes() == b'complete'
    assert not stage.exists()
