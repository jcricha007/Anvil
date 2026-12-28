"""Strict document routing for the desktop's mesh/project file picker."""

import json
from pathlib import Path

from .gmsh_import import import_gmsh
from .io import read_utf8_text
from .mesh import MeshDefinition
from .models import CaseError
from .regions import MeshProject


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CaseError("Mesh document contains a duplicate JSON field.")
        result[key] = value
    return result


def read_mesh_document(path: str | Path, *, source_units: str = "") -> MeshProject:
    """Recognize a project without discarding its conditions or rescaling SI JSON."""
    path = Path(path)
    if path.suffix.lower() == ".msh":
        mesh = import_gmsh(path, units=source_units)
        return MeshProject(name=mesh.name, mesh=mesh)
    try:
        data = json.loads(read_utf8_text(path), object_pairs_hook=_unique_fields)
    except json.JSONDecodeError as exc:
        raise CaseError("Expected a UTF-8 ANVIL mesh or mesh-project JSON document.") from exc
    if not isinstance(data, dict):
        raise CaseError("Mesh document must be a JSON object.")
    if data.get("kind") == "structural_project":
        raise CaseError("This is a structural project. Open it with the Structural Project workbench.")
    if "mesh" in data or "setup" in data:
        return MeshProject.model_validate(data)
    if "project" in data or "plate" in data:
        raise CaseError("This is a study request. Open its mesh-project JSON in the desktop, or run the study with the CLI.")
    if "material" in data or "constraints" in data or "analysis" in data:
        raise CaseError("This is a solver case. Use Open case in the workbench header.")
    if "displacement_m" in data or "files" in data:
        raise CaseError("This is a result or run manifest. Use Open run to restore its exported run folder.")
    mesh = MeshDefinition.model_validate(data)
    return MeshProject(name=mesh.name, mesh=mesh)
