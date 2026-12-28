"""A mesh-project JSON file must not give two meanings to a single key."""
import json
from pathlib import Path
import tempfile
import unittest

from anvil.documents import read_mesh_document
from anvil.models import CaseError


class MeshDocumentFieldsTest(unittest.TestCase):
    def test_duplicate_top_level_and_nested_keys_are_refused(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "tension-mesh-project.json"
        data = example.read_text(encoding="utf-8")
        source = json.loads(data)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "document.json"
            path.write_text(data, encoding="utf-8")
            self.assertEqual(read_mesh_document(path).name, source["name"])
            for value in (source["name"], source["mesh"]["name"]):
                with self.subTest(value=value):
                    field = '"name": ' + json.dumps(value)
                    self.assertIn(field, data)
                    path.write_text(data.replace(field, '"name": "overwritten", ' + field, 1), encoding="utf-8")
                    with self.assertRaisesRegex(CaseError, "duplicate JSON field"):
                        read_mesh_document(path)
