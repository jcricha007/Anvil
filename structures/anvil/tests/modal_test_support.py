"""Recorded native study fixture; ZIP preserves exact bytes on Windows."""

from pathlib import Path
import zipfile


def extract_study(output):
    target = Path(output) / "recorded-modal-study"
    target.mkdir(parents=True)
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/modal_study_native/square.zip"
    ) as archive:
        archive.extractall(target)  # Trusted, repository-owned fixture only.
    return target
