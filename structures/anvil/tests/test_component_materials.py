from pathlib import Path
from base64 import b64encode
import hashlib
import json

import pytest

from anvil.assemblies import BondedAssemblyCase, render_assembly_deck
from anvil.component_materials import assign_assembly, structural_identity


def test_manifest_requires_unambiguous_geometry_and_unchanged_step():
    bodies = [dict(tag=1, volume_m3=0.5), dict(tag=2, volume_m3=0.5)]
    record = dict(sha256=hashlib.sha256(b"header\nbody").hexdigest(), channels=[],
                  bodies=[dict(key="left", volume_m3=.5, center_m=[0, -1, 0]),
                          dict(key="right", volume_m3=.5, center_m=[0, 1, 0])])
    raw = b"header\n/*HELIX-STRUCTURE-1 " + b64encode(json.dumps(record).encode()) + b"*/\nbody"
    assert structural_identity(raw, bodies, lambda i: (0, 1, 0)) is None
    assert all("component" not in b for b in bodies)
    assert structural_identity(raw, bodies, lambda i: (0, 3-2*i, 0)) == []
    assert [b["component"] for b in bodies] == ["right", "left"]
    with pytest.raises(ValueError, match="changed"):
        structural_identity(raw + b"changed", bodies, lambda i: (0, 0, 0))


def test_assembly_assignments_reach_native_deck_without_mutating_other_parts():
    fixture = Path(__file__).parent / "fixtures/assembly_native/two_material/request.json"
    case = BondedAssemblyCase.model_validate_json(fixture.read_bytes())
    link = dict(name="Card A r1", E=31e9, nu=.27, density=2100)
    with pytest.raises(ValueError, match="Unmatched"):
        assign_assembly(case, {"not-a-body": link})
    revised = assign_assembly(case, {"right": link})
    assert revised.bodies[0] == case.bodies[0]
    assert revised.bodies[1].material.young_modulus_pa == 31e9
    assert render_assembly_deck(revised) != render_assembly_deck(case)
