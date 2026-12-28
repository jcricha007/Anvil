"""Repository-owned ZIP retains native bytes across Windows checkouts."""

from pathlib import Path
import zipfile


def extract_prestressed(output):
    target = Path(output) / "recorded-prestressed"
    target.mkdir(parents=True)
    with zipfile.ZipFile(
        Path(__file__).parent / "fixtures/prestressed_native/elastic.zip"
    ) as z:
        z.extractall(target)
    return target
