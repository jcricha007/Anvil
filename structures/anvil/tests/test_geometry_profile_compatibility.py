"""Adding a mesh profile must preserve old hashes and explicit new profiles."""
import hashlib
import json

import pytest
from anvil.io import case_digest
from anvil.mesh_refinement import RefinedBoxGeometry
from anvil.nonlinear_studies import NonlinearStudyRequest
from anvil.solids import SolidGeometry


def digest(data):
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


@pytest.mark.parametrize("profile", [None, "standard", "thin_features"])
def test_saved_geometry_profile_and_hash_roundtrip(profile):
    original = SolidGeometry().model_dump(mode="json")
    original.pop("cad_mesh_profile", None)
    if profile is not None:
        original["cad_mesh_profile"] = profile
    request = SolidGeometry.model_validate(original)
    assert request.cad_mesh_profile == (profile or "standard")
    assert case_digest(request) == digest(original)
    assert json.loads(request.model_dump_json()) == original
    assert request.matches_provenance(original)


@pytest.mark.parametrize("explicit", [False, True])
def test_nested_study_request_retains_archived_identity(explicit):
    raw = NonlinearStudyRequest(geometry=SolidGeometry(
        length_m=0.06, width_m=0.03, height_m=0.02, mesh_size_m=0.025,
    )).model_dump(mode="json")
    raw["geometry"].pop("cad_mesh_profile", None)
    if explicit:
        raw["geometry"]["cad_mesh_profile"] = "standard"
    request = NonlinearStudyRequest.model_validate(raw)
    assert case_digest(request) == digest(raw)
    assert ("cad_mesh_profile" in request.geometry_at(1).model_dump()) is explicit


def test_default_profile_comparison_preserves_other_provenance_checks():
    request = SolidGeometry(cad_mesh_profile="standard")
    legacy = request.model_dump()
    del legacy["cad_mesh_profile"]
    assert request.matches_provenance(legacy)
    implicit = SolidGeometry.model_validate(legacy)
    assert implicit.matches_provenance(request.model_dump())
    for bad in (None, {}, dict(legacy, unknown=True), dict(legacy, mesh_size_m=0.02),
                dict(legacy, cad_mesh_profile="thin_features"), dict(legacy, cad_mesh_profile=None)):
        assert not request.matches_provenance(bad)
    del legacy["step_units"]
    assert not request.matches_provenance(legacy)


def test_profile_edit_changes_identity_and_is_not_dropped():
    request = SolidGeometry()
    original = case_digest(request)
    request.cad_mesh_profile = "thin_features"
    assert case_digest(request) != original
    assert request.model_dump()["cad_mesh_profile"] == "thin_features"
    assert SolidGeometry.model_validate_json(request.model_dump_json()) == request


def test_refinement_profile_compatibility_retains_refinement_parameters():
    request = RefinedBoxGeometry(region="xmin", fine_size_m=0.01, transition_m=0.04)
    legacy = request.model_dump()
    legacy.pop("cad_mesh_profile", None)
    assert request.matches_provenance(dict(legacy, cad_mesh_profile="standard"))
    assert not request.matches_provenance(dict(legacy, fine_size_m=0.02))
    assert not request.matches_provenance(dict(legacy, region="xmax"))
    assert case_digest(RefinedBoxGeometry.model_validate(legacy)) == digest(legacy)
