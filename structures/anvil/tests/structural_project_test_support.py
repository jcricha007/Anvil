"""Native fixture bytes survive text-converting Windows checkouts."""

from pathlib import Path
import zipfile


def extract_project(output):
    target = Path(output) / "recorded-project"
    target.mkdir(parents=True)
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/structural_project_native/composite.zip"
    ) as z:
        z.extractall(target)
    return target
