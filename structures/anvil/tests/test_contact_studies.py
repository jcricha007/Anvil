import csv
import json
from pathlib import Path
from threading import Event
import zipfile
import numpy as np
import pytest
from anvil.contact import ContactRecipe, ContactRequest, render_contact_deck
from anvil.contact_results import contact_result
from anvil.contact_studies import (
    ContactStudy,
    ContactStudyReview,
    run_contact_study,
    read_contact_study,
    target_samples,
    compare_samples,
)
from anvil.contact_runs import read_contact_run
from anvil.cli import main
from anvil.models import CaseError
from anvil.io import case_digest
from anvil.nonlinear_study_archives import seal_study
from contact_test_support import box_mesh

FIXTURE = Path(__file__).parent / "fixtures/contact_study_native/poisson.zip"


@pytest.fixture
def study(tmp_path):
    root = tmp_path / "study with spaces"
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(root)
    return root


@pytest.mark.parametrize(
    "change",
    [
        dict(mesh_factors=[1, 1, 0.75]),
        dict(mesh_factors=[0.5, 1, 2]),
        dict(mesh_factors=[1.2, 1, 0.1]),
        dict(penalty_factors=[1, 2, 3]),
        dict(penalty_factors=[0.1, 1, 1]),
        dict(mesh_relative_limit=0),
        dict(penalty_relative_limit=float("nan")),
        dict(recipe=ContactRecipe(approach_targets_m=[-1e-5])),
        dict(penalty_factors=[1e-12, 1, 10]),
    ],
)
def test_invalid_plan(change):
    with pytest.raises(ValueError):
        ContactStudy(**change)


@pytest.mark.parametrize("nu", [-0.1, 0.351, 0.5, float("nan")])
def test_unqualified_poisson(nu):
    with pytest.raises(ValueError):
        ContactRecipe(right_young_pa=70e9, poisson_ratio=nu)


def test_material_scope_and_legacy_deck():
    with pytest.raises(ValueError, match="equal Young"):
        ContactRecipe(poisson_ratio=0.3)
    p = ContactRecipe(right_young_pa=70e9, poisson_ratio=0.3)
    r = ContactRequest(recipe=p, left=box_mesh(), right=box_mesh(2))
    assert "*ELASTIC\n7.000000000000e+10,3.000000000000e-01" in render_contact_deck(r)
    assert p.reference(1.5e-5)["force_n"] == pytest.approx(1748.47008867)
    assert ContactStudy().recipe_at("mesh", 2) == ContactStudy().recipe_at("penalty", 1)
    with pytest.raises(CaseError):
        ContactStudy().recipe_at("other", 0)


def test_cancel_before_preparation(tmp_path):
    event = Event()
    event.set()
    with pytest.raises(CaseError, match="cancelled"):
        run_contact_study(ContactStudy(), tmp_path, cancel_event=event)
    assert not list(tmp_path.iterdir())


def test_native_study_replay_export_and_poisson_fields(study, tmp_path):
    review = ContactStudyReview(study)
    result = review.loaded["results"]
    assert result["criteria_met"] and result["refinement_realized"]
    assert (
        result["mesh"][0]["elements"]
        < result["mesh"][1]["elements"]
        < result["mesh"][2]["elements"]
    )
    forces = [r["samples"][0]["force_n"] for r in result["penalty"]]
    assert forces[0] < forces[1] < forces[2]
    assert result["penalty"][-1]["measured_penetration_fraction"] < 0.005
    child = read_contact_run(review.child("mesh", 1))
    f = next(f for f in child["result"]["frames"] if f["pseudo_time"] == 1)
    p = child["request"].recipe
    x, _ = child["request"].arrays()
    u = np.asarray(f["displacement_m"])
    expected = (
        p.poisson_ratio * p.reference(f["approach_m"])["pressure_pa"] / p.left_young_pa
    )
    np.testing.assert_allclose(u[:, 1:], expected * x[:, 1:], atol=3e-11, rtol=0)
    assert f["checks"]["reference_transverse_stress_pa"]["utilization"] <= 1
    assert child["result"]["frames"][-1]["state"] == "closed"
    out = review.export_csv(tmp_path / "study.csv")
    with out.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 6 and {r["series"] for r in rows} == {"mesh", "penalty"}
    assert all(r["study_sha256"] == case_digest(review.loaded["request"]) for r in rows)
    with pytest.raises(FileExistsError):
        review.export_csv(out)
    with pytest.raises(CaseError):
        review.export_csv(study / "inside.csv")


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "checksum",
        "unlisted",
        "linked",
        "status",
        "comparison",
        "duplicate",
        "recipe",
        "mesh_reuse",
        "solver_identity",
    ],
)
def test_study_tampering_refused(study, mutation, tmp_path):
    report = json.loads((study / "run.json").read_text())
    if mutation == "missing":
        report["records"]["mesh"].pop()
    elif mutation == "checksum":
        (study / "request.json").write_text("{}")
    elif mutation == "unlisted":
        (study / "unexpected.txt").write_text("unexpected")
    elif mutation == "linked":
        try:
            (study / "linked").symlink_to(tmp_path)
        except OSError:
            pytest.skip("Symlink privilege unavailable")
    elif mutation == "status":
        report["status"] = "failed"
    elif mutation == "comparison":
        report["results"]["mesh_changes"][-1]["force_n"] += 0.01
    elif mutation == "duplicate":
        report["records"]["mesh"][0] = report["records"]["mesh"][1]
    elif mutation == "recipe":
        request = json.loads((study / "request.json").read_text())
        request["recipe"]["initial_gap_m"] *= 1.01
        (study / "request.json").write_text(json.dumps(request))
        report["request_sha256"] = case_digest(ContactStudy.model_validate(request))
        seal_study(study, report)
    elif mutation == "mesh_reuse":
        report["records"]["penalty"][1] = report["records"]["mesh"][0]
    elif mutation == "solver_identity":
        child = study / report["records"]["mesh"][0]
        cr = json.loads((child / "run.json").read_text())
        cr["executable_sha256"] = "a" * 64
        (child / "run.json").write_text(json.dumps(cr))
        seal_study(study, report)
    (study / "run.json").write_text(json.dumps(report))
    with pytest.raises((CaseError, ValueError)):
        read_contact_study(study)


def test_criteria_not_met_is_reviewable_and_cli_nonzero(study, tmp_path, capsys):
    plan = ContactStudy.model_validate_json((study / "request.json").read_text())
    plan.penalty_relative_limit = 1e-8
    (study / "request.json").write_text(plan.model_dump_json())
    report = json.loads((study / "run.json").read_text())
    from anvil.contact_studies import derive_study

    report["request_sha256"] = case_digest(plan)
    report["results"] = derive_study(study, plan, report)
    report.update(passed=False, status="criteria_not_met")
    seal_study(study, report)
    review = ContactStudyReview(study)
    assert not review.loaded["results"]["criteria_met"]
    assert main(["inspect-contact-study", str(study)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "criteria_not_met"
    review.export_csv(tmp_path / "not-met.csv")


def test_stale_export_and_child_refused(study, tmp_path):
    review = ContactStudyReview(study)
    report = json.loads((study / "run.json").read_text())
    report["extra"] = "changed"
    (study / "run.json").write_text(json.dumps(report))
    with pytest.raises(CaseError, match="changed"):
        review.export_csv(tmp_path / "stale.csv")
    with pytest.raises(CaseError, match="changed"):
        review.child("mesh", 0)
    assert not (tmp_path / "stale.csv").exists()


def test_schema_and_target_identity(capsys):
    assert main(["contact-study-schema"]) == 0
    assert "mesh_factors" in json.loads(capsys.readouterr().out)["properties"]
    with pytest.raises(CaseError):
        target_samples(
            dict(
                request=ContactRequest(
                    recipe=ContactRecipe(), left=box_mesh(), right=box_mesh()
                ),
                result=dict(frames=[]),
            )
        )
    with pytest.raises(CaseError):
        compare_samples(
            [dict(target=1, approach_m=0)], [dict(target=2, approach_m=0)], {}
        )


def test_poisson_native_field_tamper_detected(study):
    report = json.loads((study / "run.json").read_text())
    child = read_contact_run(study / report["records"]["mesh"][1])
    path = child["directory"] / "native/model.dat"
    dat = path.read_text()
    # Recompute the unchanged output with a changed constitutive law: equality of
    # scalar axial E alone must not bypass full 3D constitutive verification.
    data = child["request"].model_dump()
    data["recipe"]["poisson_ratio"] = 0.25
    result = contact_result(
        ContactRequest.model_validate(data),
        dat,
        (child["directory"] / "native/model.sta").read_text(),
    )
    assert not result["passed"]
    assert any(
        f["checks"]["constitutive_stress_pa"]["utilization"] > 1
        for f in result["frames"]
    )


def test_opening_rigid_translation_replay_roundoff_is_narrow(tmp_path):
    import copy
    from anvil.contact_runs import _same_result

    with zipfile.ZipFile(FIXTURE.with_name("opening.zip")) as z:
        z.extractall(tmp_path)
    loaded = read_contact_run(tmp_path)
    result = loaded["result"]
    assert result["passed"] and all(f["state"] == "open" for f in result["frames"])
    replay = copy.deepcopy(result)
    check = replay["frames"][-1]["checks"]["kinematic_strain"]
    check["error"] += (
        2.2e-19  # observed rigid-translation cancellation across BLAS kernels
    )
    check["utilization"] = check["error"] / check["limit"]
    assert _same_result(result, replay)
    check["error"] += 1e-15
    check["utilization"] = check["error"] / check["limit"]
    assert not _same_result(result, replay)
    changed_limit = copy.deepcopy(result)
    changed_limit["frames"][-1]["checks"]["kinematic_strain"]["limit"] *= 2
    assert not _same_result(result, changed_limit)
