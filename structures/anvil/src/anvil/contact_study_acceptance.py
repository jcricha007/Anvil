"""Fresh native sensitivity and Poisson-response qualification."""

from .contact import ContactRecipe, ContactRequest
from .contact_runs import solve_contact, read_contact_run
from .contact_studies import (
    ContactStudy,
    run_contact_study,
    read_contact_study,
    ContactStudyReview,
)
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget
from .models import CaseError


def contact_study_acceptance(root="runs", *, executable=None):
    plan = ContactStudy()
    folder = new_run(plan, root, "contact-study-acceptance")
    report = dict(
        kind="contact_study_acceptance", status="failed", passed=False, benchmarks=[]
    )
    try:
        path = run_contact_study(plan, folder / "studies", executable=executable)
        loaded = read_contact_study(path)
        if not loaded["results"]["criteria_met"]:
            raise CaseError("Default contact study did not meet sensitivity criteria.")
        report["study_directory"] = str(path)
        report["launch_directory"] = str(path)
        report["results"] = loaded["results"]
        ContactStudyReview(path).export_csv(folder / "study.csv")
        source = read_contact_run(path / loaded["report"]["records"]["mesh"][1])
        for name, change in [
            ("poisson_015", dict(poisson_ratio=0.15)),
            (
                "poisson_035_touching",
                dict(poisson_ratio=0.35, initial_gap_m=0, approach_targets_m=[5e-6, 0]),
            ),
            ("poisson_030_opening", dict(approach_targets_m=[-5e-6])),
            ("zero_poisson_limit", dict(poisson_ratio=0.0)),
        ]:
            recipe = ContactRecipe.model_validate(
                dict(source["request"].recipe.model_dump(), **change)
            )
            request = ContactRequest(
                recipe=recipe,
                left=source["request"].left,
                right=source["request"].right,
            )
            run = solve_contact(request, folder / "solves", executable=executable)
            child = read_contact_run(run)
            if (
                child["report"]["executable_sha256"]
                != source["report"]["executable_sha256"]
            ):
                raise CaseError("Acceptance changed native executable.")
            peak = max(
                child["result"]["frames"],
                key=lambda f: f["contact_force_on_right_n"][0],
            )
            report["benchmarks"].append(
                dict(
                    name=name,
                    directory=str(run),
                    peak_force_n=peak["contact_force_on_right_n"][0],
                    worst_check=max(
                        v["utilization"]
                        for f in child["result"]["frames"]
                        for v in f["checks"].values()
                    ),
                )
            )
            check_study_budget(folder)
        report.update(status="benchmarks_passed", passed=True, directory=str(folder))
        return report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        seal_study(folder, report)
