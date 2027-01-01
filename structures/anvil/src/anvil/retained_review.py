"""Run retained comparisons in the installed-study worker, never a solver process."""
from pathlib import Path

from .beam_archives import _bytes
from .fitted_case import digest


def execute(view, settings, progress, *, wall):
    from . import fitted_exchange, fitted_flights
    module = fitted_exchange if wall else fitted_flights
    path = Path(settings["plan_file"]).resolve(strict=True)
    plan = module.Plan.model_validate_json(_bytes(path, 1024**2))
    base = path.parent
    entries = [plan] if wall else plan.cases
    if not any((base/e.directory).resolve()==Path(view["root"]).resolve()
               and e.preview_sha256==view["preview"]["sha256"] for e in entries):
        raise ValueError("The plan must include the open retained assembly and preview.")
    action = module.exchange if wall else module.compare
    return dict(plan_sha256=digest(plan.model_dump(mode="json")), **action(plan,base,progress=progress))


def flights(view, settings, progress):
    return execute(view,settings,progress,wall=False)


def replay(view, settings, progress):
    return execute(view,settings,progress,wall=True)
