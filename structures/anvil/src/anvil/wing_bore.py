"""Root fit sensitivity with a drilled STEP kit and compression-only radial bearing."""
import argparse
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, FiniteFloat, model_validator

from . import fitted_adaptive, fitted_contact, fitted_study, wing_faces, wing_fixture, wing_reference
from .beam_archives import _bytes
from .fitted_case import digest
from .models import Record


class Fit(Record):
    source: str = Field(min_length=1, max_length=300)
    origin: Literal["illustrative", "measured dimensions"]
    hole_mm: FiniteFloat = Field(ge=.8, le=1.3)
    pin_mm: FiniteFloat = Field(gt=0.)
    depth_mm: FiniteFloat = Field(ge=1., le=3.)
    fastener_n_m: FiniteFloat = Field(gt=0., le=1.e13)

    @model_validator(mode="after")
    def fits(self):
        if not self.source.strip() or not .9*self.hole_mm <= self.pin_mm <= self.hole_mm:
            raise ValueError("Provide a source and a pin between 90% and 100% of the bore diameter.")
        return self


EXAMPLE = Fit(source="synthetic wing, line-to-line", origin="illustrative",
              hole_mm=1., pin_mm=1., depth_mm=1.5, fastener_n_m=1.e7)


def level(root, fit, pin, case, order, target, progress=print):
    cfg = wing_reference.reference(pin, case, order, 1)
    bonds = wing_faces.patches(16)
    del bonds["Spar|Root #1"]
    cfg.update(size_mm=1.5, distributed_bearing=True, face_patches=bonds,
               fastener_n_m=fit.fastener_n_m, refinement=dict(bore_mm=target, bore_radius_mm=1.1))
    path, preview = fitted_study.prepare(root/"kit", cfg, root/"levels", progress=progress)
    view = fitted_study.study(path, solve_pin=preview, include_operators=True, progress=progress)
    wing_reference.balance(view["report"], case)
    # The old undrilled probe falls inside the void. Keep one new probe in the ligament.
    focus = fitted_adaptive.Focus(part="Spar", centre_mm=[0., .73, -.8], radius_mm=1.7, target_mm=target)
    sites = dict(bilateral=fitted_adaptive.sample(view, focus))
    def collect(trial):
        sites["contact"] = fitted_adaptive.sample(trial, focus)
    result = fitted_contact.trial(view, progress, collect=collect)
    wing_reference.balance(dict(result, applied=view["report"]["applied"]), case)
    bolt = view["operators"][1].bolts[0]
    return dict(target_mm=target, preview_sha256=preview, directory=path.relative_to(root).as_posix(),
                cells=len(view["cells"]), nodes=len(view["x"]), sites=sites, contact=result,
                wall_coverage={n: m["coverage"] for n, m in bolt.members.items()})


def run(root, fit, case="shear", order="C3D10", progress=print):
    root = Path(root).absolute()
    fit = Fit.model_validate(fit)
    root.mkdir(parents=True)
    pin = wing_fixture.kit(root/"kit", bore=fit)
    levels = [level(root, fit, pin, case, order, size, progress) for size in (.4, .28, .2)]
    checks = {k: fitted_adaptive.diagnose([r["sites"][k] for r in levels], .05)
              for k in ("bilateral", "contact")}
    values = [r["contact"]["fasteners"][0]["members"]["Spar"]["peak_pressure_pa"] for r in levels]
    changes = [abs(a/b-1.) if b > 0. else None for a, b in zip(values, values[1:])]
    if any(v is None or v > .05 for v in changes):
        checks["contact"]["warnings"].append("Review pressure convergence or absence of bearing contact.")
        checks["contact"]["local_status"] = "review"
    data = dict(fit=fit.model_dump(mode="json"), case=case, order=order, step_sha256=pin,
                levels=levels, checks=checks, pressure_changes=changes, strength="unqualified")
    record = dict(data=data, sha256=digest(data))
    (root/"bore.json").write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf8")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fit", type=Path)
    parser.add_argument("--case", choices=["shear", "couple"], default="shear")
    parser.add_argument("--order", choices=["C3D4", "C3D10"], default="C3D10")
    args = parser.parse_args()
    fit = Fit.model_validate_json(_bytes(args.fit, 65536)) if args.fit else EXAMPLE
    record = run(args.directory, fit, args.case, args.order)
    print(record["data"]["checks"])


if __name__ == "__main__":
    main()
