"""CLI routes for planar contact preparation, native solve and portable replay."""

import json
from pathlib import Path
from .contact import ContactRecipe, prepare_contact, render_contact_deck
from .contact_runs import solve_contact, ContactReview
from .beam_archives import _bytes


def configure(subs):
    for name in ("run-contact", "export-contact-input"):
        p = subs.add_parser(name)
        p.add_argument("request", type=Path)
        p.add_argument("--output", type=Path, default=Path("runs"))
        if name == "run-contact":
            p.add_argument("--executable", type=Path)
    for name in ("inspect-contact-run", "export-contact-csv", "export-contact-vtu"):
        p = subs.add_parser(name)
        p.add_argument("run", type=Path)
        if name != "inspect-contact-run":
            p.add_argument("--output", type=Path, required=True)
        if name == "export-contact-vtu":
            p.add_argument("--row", type=int, default=0)
    p = subs.add_parser("acceptance-contact")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    subs.add_parser("contact-schema")
    for name in (
        "run-contact-study",
        "inspect-contact-study",
        "export-contact-study-csv",
    ):
        p = subs.add_parser(name)
        p.add_argument("request", type=Path)
        if name != "inspect-contact-study":
            p.add_argument("--output", type=Path, required=True)
        if name == "run-contact-study":
            p.add_argument("--executable", type=Path)
    p = subs.add_parser("acceptance-contact-studies")
    p.add_argument("--output", type=Path, default=Path("runs"))
    p.add_argument("--executable", type=Path)
    subs.add_parser("contact-study-schema")


def dispatch(args):
    if args.command in (
        "run-contact-study",
        "inspect-contact-study",
        "export-contact-study-csv",
        "contact-study-schema",
    ):
        from .contact_studies import ContactStudy, ContactStudyReview, run_contact_study

        if args.command == "contact-study-schema":
            payload = ContactStudy.model_json_schema()
        elif args.command == "run-contact-study":
            plan = ContactStudy.model_validate_json(_bytes(args.request))
            path = run_contact_study(plan, args.output, executable=args.executable)
            review = ContactStudyReview(path)
            payload = dict(
                directory=str(path),
                status=review.loaded["report"]["status"],
                results=review.loaded["results"],
            )
        elif args.command == "inspect-contact-study":
            review = ContactStudyReview(args.request)
            payload = dict(
                status=review.loaded["report"]["status"],
                results=review.loaded["results"],
            )
        else:
            payload = dict(
                file=str(ContactStudyReview(args.request).export_csv(args.output))
            )
    elif args.command == "acceptance-contact-studies":
        from .contact_study_acceptance import contact_study_acceptance

        payload = contact_study_acceptance(args.output, executable=args.executable)
    elif args.command in ("run-contact", "export-contact-input"):
        recipe = ContactRecipe.model_validate_json(_bytes(args.request))
        r = prepare_contact(recipe, args.output / "meshes")
        if args.command == "run-contact":
            path = solve_contact(r, args.output / "solves", executable=args.executable)
            review = ContactReview(path)
            payload = dict(
                directory=str(path),
                passed=review.loaded["result"]["passed"],
                status="contact_checks_passed",
            )
        else:
            from .engineering_runs import new_run, seal_run

            path = new_run(r, args.output, "contact-input")
            (path / "model.inp").write_bytes(render_contact_deck(r).encode("ascii"))
            payload = dict(
                directory=str(path),
                status="export_only",
                native_solver_executed=False,
                passed=False,
            )
            seal_run(path, payload)
    elif args.command in (
        "inspect-contact-run",
        "export-contact-csv",
        "export-contact-vtu",
    ):
        review = ContactReview(args.run)
        if args.command == "inspect-contact-run":
            payload = dict(
                status="contact_checks_passed",
                passed=True,
                frames=len(review.loaded["result"]["frames"]),
                scope=review.loaded["result"]["scope"],
            )
        elif args.command == "export-contact-csv":
            payload = dict(file=str(review.export_csv(args.output)))
        else:
            payload = dict(file=str(review.export_vtu(args.output, args.row)))
    elif args.command == "acceptance-contact":
        from .contact_acceptance import contact_acceptance

        payload = contact_acceptance(args.output, executable=args.executable)
    elif args.command == "contact-schema":
        payload = ContactRecipe.model_json_schema()
    else:
        return None
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 1 if payload.get("status") == "criteria_not_met" else 0
