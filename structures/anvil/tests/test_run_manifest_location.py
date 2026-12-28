import tempfile
import unittest
from pathlib import Path

from anvil.archives import read_run
from anvil.models import CaseError


class RunManifestLocationTests(unittest.TestCase):
    def test_folder_requires_regular_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            for manifest_as_directory in (False, True):
                with self.subTest(manifest_as_directory=manifest_as_directory):
                    if manifest_as_directory:
                        (path / "manifest.json").mkdir()
                    with self.assertRaisesRegex(CaseError, "regular manifest.json file"):
                        read_run(path)


if __name__ == "__main__":
    unittest.main()
