import pytest

from anvil.documents import read_mesh_document
from anvil.models import CaseError


def test_structural_project_gets_actionable_picker_guidance(tmp_path):
    source = tmp_path / "project.json"
    source.write_text('{"kind": "structural_project", "mesh": {}}', encoding="utf-8")
    with pytest.raises(CaseError, match="Structural Project workbench"):
        read_mesh_document(source)
