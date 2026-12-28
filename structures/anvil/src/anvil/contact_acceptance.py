"""Fresh CalculiX qualification of gap closure, unloading and penalty sensitivity."""

from .contact import ContactRecipe, ContactRequest, prepare_contact
from .contact_runs import solve_contact, read_contact_run, ContactReview
from .engineering_runs import new_run
from .nonlinear_study_archives import seal_study, check_study_budget
from .models import CaseError


def contact_acceptance(root="runs", *, executable=None):
    base = ContactRecipe()
    folder = new_run(base, root, "contact-acceptance")
    report = dict(kind="contact_acceptance", status="failed", passed=False, records=[])
    try:
        prepared = prepare_contact(base, folder / "meshes")
        specs = [
            ("closure_release", {}),
            ("opening", dict(approach_targets_m=[-5e-6])),
            ("touching", dict(initial_gap_m=0.0, approach_targets_m=[5e-6, 0.0])),
            ("softer_penalty", dict(penalty_pa_per_m=1e14)),
            ("swapped_meshes", dict(left_mesh_size_m=0.009, right_mesh_size_m=0.012)),
            ("refined_interfaces", dict(interface_size_m=0.006)),
        ]
        identities = set()
        for name, changes in specs:
            recipe = ContactRecipe.model_validate(dict(base.model_dump(), **changes))
            if name == "refined_interfaces":
                r = prepare_contact(recipe, folder / "meshes")
            else:
                meshes = (
                    (prepared.right, prepared.left)
                    if name == "swapped_meshes"
                    else (prepared.left, prepared.right)
                )
                r = ContactRequest(recipe=recipe, left=meshes[0], right=meshes[1])
            path = solve_contact(r, folder / "solves", executable=executable)
            loaded = read_contact_run(path)
            identities.add(loaded["report"]["executable_sha256"])
            if len(identities) != 1:
                raise CaseError("Contact benchmarks require one executable identity.")
            frames = loaded["result"]["frames"]
            peak = max(frames, key=lambda f: f["contact_force_on_right_n"][0])
            if name == "opening" and any(f["state"] != "open" for f in frames):
                raise CaseError("Opening benchmark transmitted contact.")
            if name in {
                "closure_release",
                "softer_penalty",
                "swapped_meshes",
                "refined_interfaces",
            } and (peak["state"] != "closed" or frames[-1]["state"] != "open"):
                raise CaseError("Contact benchmark failed closure/release.")
            report["records"].append(
                dict(
                    name=name,
                    directory=str(path),
                    elements=len(r.left.tetrahedra) + len(r.right.tetrahedra),
                    peak_force_n=peak["contact_force_on_right_n"][0],
                    final_gap_m=frames[-1]["signed_gap_m"],
                    max_check_utilization=max(
                        v["utilization"] for f in frames for v in f["checks"].values()
                    ),
                )
            )
            if name == "closure_release":
                report["launch_directory"] = str(path)
                ContactReview(path).export_csv(folder / "closure-release.csv")
            check_study_budget(folder)
        report.update(status="benchmarks_passed", passed=True, directory=str(folder))
        return report
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        seal_study(folder, report)
