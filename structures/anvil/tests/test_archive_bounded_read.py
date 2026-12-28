from pathlib import Path

import pytest

from anvil.archives import _bounded_bytes
from anvil.models import CaseError


def test_archive_read_is_bounded_even_when_preflight_size_is_stale(monkeypatch):
    class Source:
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def read(self, size):
            assert size == 9
            return b"x" * size
    def open_archive(self, mode):
        assert mode == "rb"
        return Source()
    monkeypatch.setattr(Path, "open", open_archive)
    with pytest.raises(CaseError, match="attachment.json.*read limit"):
        _bounded_bytes(Path("attachment.json"), 8, "attachment.json")


def test_archive_read_accepts_exact_limit(tmp_path):
    source = tmp_path / "source.json"
    source.write_bytes(b"12345678")
    assert _bounded_bytes(source, 8, "source.json") == b"12345678"
