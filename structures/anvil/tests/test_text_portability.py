"""ANVIL text readers accept portable UTF-8 files with or without a BOM."""
import codecs
from pathlib import Path
import unittest

from anvil.io import read_utf8_text
from anvil.models import CaseError
from tempfile import TemporaryDirectory


class TextPortabilityTest(unittest.TestCase):
    def test_optional_bom_is_removed_before_parsing(self):
        text = '{"name":"Café"}'
        with TemporaryDirectory() as directory:
            path = Path(directory) / "record.json"
            for prefix in (b"", codecs.BOM_UTF8):
                with self.subTest(prefix=prefix):
                    path.write_bytes(prefix + text.encode("utf-8"))
                    self.assertEqual(read_utf8_text(path), text)

    def test_invalid_utf8_still_has_a_readable_diagnostic(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "record.json"
            path.write_bytes(b"\xff")
            with self.assertRaisesRegex(CaseError, "expected UTF-8 text"):
                read_utf8_text(path)
