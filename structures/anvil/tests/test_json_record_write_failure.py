from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from anvil.io import write_json_record


class BrokenRecord:
    def model_dump_json(self, **kwargs):
        raise ValueError("serialization failed")


class UnencodableRecord:
    def model_dump_json(self, **kwargs):
        return chr(0xD800)


class JsonWriteFailureTests(unittest.TestCase):
    def test_preflight_failure_does_not_create_or_truncate_file(self):
        with TemporaryDirectory() as directory:
            existing = Path(directory) / "existing.json"
            existing.write_text("old record", encoding="utf-8")
            missing = Path(directory) / "new" / "new.json"
            for record in (BrokenRecord(), UnencodableRecord()):
                with self.subTest(record=type(record).__name__):
                    with self.assertRaises(ValueError):
                        write_json_record(record, existing, overwrite=True)
                    self.assertEqual(existing.read_text(encoding="utf-8"), "old record")
                    with self.assertRaises(ValueError):
                        write_json_record(record, missing)
                    self.assertFalse(missing.parent.exists())
