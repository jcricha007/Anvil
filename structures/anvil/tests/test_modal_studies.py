import copy
import json
import threading
import pytest
from pydantic import ValidationError
from anvil.io import case_digest, write_json_record
from anvil.models import CaseError
from anvil.modal_studies import ModalStudyRequest, run_modal_study
from anvil.modal_study_archives import (
    read_modal_study,
    derive_modal_study,
    export_modal_study_csv,
)
from anvil.nonlinear_study_archives import seal_study
from anvil.mystran_native import NativeCheckError
from modal_test_support import extract_study

pytest.importorskip("scipy")


@pytest.mark.parametrize(
    "changes",
    [
        dict(mesh_levels=2),
        dict(mesh_levels=True),
        dict(mesh_ratio=1),
        dict(modes=19),
        dict(modes=True),
        dict(modes=18, guard_modes=3),
        dict(guard_modes=0),
        dict(density_kg_m3=0),
        dict(density_kg_m3=float("nan")),
        dict(timeout_s=0),
        dict(cluster_relative_gap=0),
        dict(minimum_correlation=0.2),
        dict(assignment_margin_minimum=0),
        dict(frequency_tolerance_relative=0),
        dict(mass_fraction_tolerance_absolute=-1),
    ],
)
def test_invalid_requests(changes):
    with pytest.raises(ValidationError):
        ModalStudyRequest(**changes)


def test_only_same_generated_box_geometry():
    from anvil.solids import SolidGeometry

    with pytest.raises(ValidationError, match="generated box"):
        ModalStudyRequest(geometry=SolidGeometry(shape="cylinder"))


def test_recorded_study_replays_cluster_tracks_and_exports(tmp_path):
    root = extract_study(tmp_path)
    loaded = read_modal_study(root)
    assert loaded["results"]["criteria_met"]
    assert [x["elements"] for x in loaded["results"]["levels"]] == [61, 84, 143]
    for t in loaded["results"]["transitions"]:
        (group,) = t["groups"]
        assert (
            t["tracking_resolved"]
            and t["resolution_increased"]
            and t["within_tolerance"]
        )
        assert group["kind"] == "eigenspace" and group["current_modes"] == [1, 2]
        assert group["minimum_correlation"] > 0.99999
    target = export_modal_study_csv(
        root, tmp_path / "csv", expected_report=loaded["report"]
    )
    assert "eigenspace" in (target / "tracking.csv").read_text()
    manifest = json.loads((target / "manifest.json").read_text())
    assert manifest["results"] == loaded["results"]
    with pytest.raises(CaseError, match="outside"):
        export_modal_study_csv(root, root / "exports")


@pytest.mark.parametrize(
    "change",
    [
        "checksum",
        "inventory",
        "extra_file",
        "comparison",
        "child_request",
        "duplicate_child",
        "unsafe_path",
        "missing_child_manifest",
        "incomplete",
    ],
)
def test_archive_tampering_refused_even_after_resealing(tmp_path, change):
    root = extract_study(tmp_path)
    report = json.loads((root / "run.json").read_text())
    child = root / report["records"][0]["run_directory"]
    if change == "checksum":
        (child / "native/model.dat").write_bytes(
            (child / "native/model.dat").read_bytes() + b"\n"
        )
    elif change == "inventory":
        report["files"].pop(next(k for k in report["files"] if k.endswith("model.frd")))
    elif change == "extra_file":
        (root / "unbound.txt").write_text("extra")
    elif change == "comparison":
        report["results"]["transitions"][0]["groups"][0]["minimum_correlation"] = 0.8
    elif change == "child_request":
        request = ModalStudyRequest.model_validate_json(
            (root / "request.json").read_text()
        )
        request.density_kg_m3 *= 2
        write_json_record(request, root / "request.json", overwrite=True)
        report["request_sha256"] = case_digest(request)
        seal_study(root, report)  # Outer hashes alone cannot authenticate the physics.
    elif change == "duplicate_child":
        report["records"][1] = report["records"][0]
    elif change == "unsafe_path":
        report["records"][0]["run_directory"] = "../outside"
    elif change == "missing_child_manifest":
        report["files"].pop(report["records"][0]["run_directory"] + "/run.json")
    else:
        report.update(completed=False, status="cancelled")
    (root / "run.json").write_text(json.dumps(report))
    with pytest.raises((CaseError, ValidationError)):
        read_modal_study(root)


@pytest.mark.parametrize("reason", ["cut_cluster", "tight_frequency", "tight_mass"])
def test_completed_study_can_honestly_report_criteria_not_met(tmp_path, reason):
    root = extract_study(tmp_path)
    loaded = read_modal_study(root)
    request, report = loaded["request"], loaded["report"]
    if reason == "cut_cluster":
        # Same four native modes, but the requested tracked band splits the first pair.
        request.modes, request.guard_modes = 1, 3
    elif reason == "tight_frequency":
        request.frequency_tolerance_relative = 1e-6
    else:
        request.mass_fraction_tolerance_absolute = 1e-6
    write_json_record(request, root / "request.json", overwrite=True)
    result = derive_modal_study(root, request, report)
    assert not result["criteria_met"]
    if reason == "cut_cluster":
        assert not result["tracking_resolved"] and all(
            not t["groups"] for t in result["transitions"]
        )
    report.update(
        request_sha256=case_digest(request),
        results=result,
        passed=False,
        status="criteria_not_met",
    )
    seal_study(root, report)
    assert not read_modal_study(root)["results"]["criteria_met"]
    assert export_modal_study_csv(root, tmp_path / "export").is_dir()


def test_changed_disk_cannot_export_from_existing_review(tmp_path):
    root = extract_study(tmp_path)
    loaded = read_modal_study(root)
    report = copy.deepcopy(loaded["report"])
    report["application_version"] = "changed"
    (root / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="changed since"):
        export_modal_study_csv(
            root, tmp_path / "export", expected_report=loaded["report"]
        )


def test_linked_artifact_refused(tmp_path):
    root = extract_study(tmp_path)
    try:
        (root / "linked").symlink_to(root / "request.json")
    except OSError:
        pytest.skip("Platform disallows symbolic links")
    with pytest.raises(CaseError, match="Linked"):
        read_modal_study(root)


def test_pre_cancel_retains_diagnostics_and_runs_no_solver(tmp_path, monkeypatch):
    import anvil.modal_studies as module

    monkeypatch.setattr(
        module, "calculix_executable", lambda *a: pytest.fail("native must not start")
    )
    event = threading.Event()
    event.set()
    with pytest.raises(NativeCheckError, match="cancelled") as caught:
        run_modal_study(ModalStudyRequest(), tmp_path, cancel_event=event)
    report = json.loads((caught.value.directory / "run.json").read_text())
    assert report["status"] == "cancelled" and not report["completed"]
    with pytest.raises(CaseError, match="complete"):
        read_modal_study(caught.value.directory)


def test_growing_mesh_and_both_last_changes_are_required(tmp_path, monkeypatch):
    import anvil.modal_study_archives as module

    root = extract_study(tmp_path)
    loaded = read_modal_study(root)
    original = module.compare_modes
    calls = []

    def comparison(*args, **kwargs):
        result = original(*args, **kwargs)
        if not calls:
            result["within_tolerance"] = False
        calls.append(True)
        return result

    monkeypatch.setattr(module, "compare_modes", comparison)
    result = derive_modal_study(root, loaded["request"], loaded["report"])
    assert result["tracking_resolved"] and not result["criteria_met"]
