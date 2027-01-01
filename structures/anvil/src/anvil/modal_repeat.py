"""Compare a second acquisition against a fixed model and test setup."""
import numpy as np
from pydantic import Field, FiniteFloat

from . import fitted_modal_test as modal
from .models import Record


class Repeat(Record):
    first: modal.Comparison
    second: modal.Comparison
    max_frequency_change_pct: FiniteFloat = Field(gt=0., lt=100.)
    max_damping_change: FiniteFloat = Field(gt=0., lt=1.)


def run(view, settings, progress):
    options = Repeat.model_validate(settings)
    one, two = options.first, options.second
    for key in ("specimen", "fixture", "provenance", "count", "prestress_factor",
                "frequency_limit_pct", "minimum_mac", "assumed_damping", "damping_limit"):
        if getattr(one, key) != getattr(two, key):
            raise ValueError("Keep the fixture, model, specimen and limits fixed.")
    if (one.source.strip().casefold() == two.source.strip().casefold()
            or one.peaks.strip() == two.peaks.strip()):
        raise ValueError("Supply a separate acquisition and decay record.")
    if modal.readings(one)[0] != modal.readings(two)[0]:
        raise ValueError("Keep identical signed sensor channels for both runs.")
    results = [modal.run(view, item.model_dump(), progress) for item in (one, two)]
    a,b = [{v["predicted_mode"]:v for v in r["pairs"]} for r in results]
    if a.keys() != b.keys():
        raise ValueError("Match the same set of predicted modes.")
    rows = []
    for number in sorted(a):
        left,right = a[number],b[number]
        df = 100.*(right["natural_hz"]/left["natural_hz"]-1.)
        dz = right["damping_ratio"]-left["damping_ratio"]
        ok = (left["within_bounds"] and right["within_bounds"]
              and abs(df) <= options.max_frequency_change_pct and abs(dz) <= options.max_damping_change)
        rows.append(dict(predicted_mode=number, frequency_change_pct=df, damping_change=dz,
                         mean_damping_ratio=float(np.mean([left["damping_ratio"],right["damping_ratio"]])),
                         within_bounds=bool(ok)))
    state = "repeatable within supplied limits" if all(p["within_bounds"] for p in rows) else "review"
    return dict(comparisons=results, modes=rows, provenance=one.provenance,
                disposition=state if one.provenance == "measured" else "software check only")
