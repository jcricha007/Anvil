from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from anvil.io import write_json_record


def test_failed_replacement_leaves_existing_json_and_no_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "case.json"
    path.write_bytes(b"previous")
    record = SimpleNamespace(model_dump_json=lambda **kw: '{"name":"new"}')
    replace = Mock(side_effect=OSError("replacement unavailable"))
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", replace)
        with pytest.raises(OSError, match="replacement unavailable"):
            write_json_record(record, path, overwrite=True)
    assert path.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [path]
    assert write_json_record(record, path, overwrite=True) == path
    assert path.read_bytes() == b'{"name":"new"}\n'
    assert list(tmp_path.iterdir()) == [path]


def test_read_only_destination_is_not_replaced(tmp_path):
    path = tmp_path / "case.json"
    path.write_bytes(b"previous")
    original = path.stat().st_mode
    path.chmod(original & ~0o222)
    try:
        record = SimpleNamespace(model_dump_json=lambda **kw: '{"name":"new"}')
        with pytest.raises(PermissionError, match="read-only"):
            write_json_record(record, path, overwrite=True)
        assert path.read_bytes() == b"previous"
        assert not path.stat().st_mode & 0o222
        assert list(tmp_path.iterdir()) == [path]
    finally:
        path.chmod(original)


def test_cleanup_error_does_not_hide_failed_replacement(tmp_path, monkeypatch):
    path = tmp_path / "case.json"
    path.write_bytes(b"previous")
    record = SimpleNamespace(model_dump_json=lambda **kw: '{"name":"new"}')
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", Mock(side_effect=OSError("replacement unavailable")))
        patch.setattr(Path, "unlink", Mock(side_effect=PermissionError("cleanup denied")))
        with pytest.raises(OSError, match="replacement unavailable") as error:
            write_json_record(record, path, overwrite=True)
    assert any("cleanup denied" in note for note in error.value.__notes__)
    assert path.read_bytes() == b"previous"
    for staged in tmp_path.glob(".anvil-save-*.tmp"):
        staged.unlink()
