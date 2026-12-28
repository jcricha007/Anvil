import pytest

from anvil.io import read_utf8_text
from anvil.models import CaseError


def test_folder_selection_explains_that_a_file_is_needed(tmp_path):
    folder = tmp_path / "project folder"
    folder.mkdir()
    with pytest.raises(CaseError, match="expected a file, but received a directory") as caught:
        read_utf8_text(folder)
    assert str(folder) in str(caught.value)


def test_missing_path_still_reports_original_io_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_utf8_text(tmp_path / "missing.json")
