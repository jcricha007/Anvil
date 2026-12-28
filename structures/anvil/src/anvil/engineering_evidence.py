"""High-level ANVIL structural evidence claims."""

from __future__ import annotations

from typing import Any


def summarize(result: Any = None, study: Any = None) -> list[tuple[str, str, str]]:
    if result is None:
        solve = ("Solver completion", "NOT RUN", "No structural result is loaded in this workbench session.")
        equilibrium = ("Equilibrium checks", "UNKNOWN", "Residual and force/moment balance require a completed solve.")
    else:
        solve = ("Solver completion", "RECORDED", f"{result.backend} {result.backend_version} produced a finite result package.")
        equilibrium = ("Equilibrium checks", "AVAILABLE",
            f"Free residual {result.free_residual_relative:.3g}; force balance {result.force_balance_relative:.3g}; moment balance {result.moment_balance_relative:.3g}.")
    if study is None:
        refinement = ("Mesh refinement", "MISSING", "No mesh study is loaded; a single completed solve does not establish mesh independence.")
    else:
        report = study.report
        refinement = ("Mesh refinement", "RECORDED",
            f"{len(report.levels)} level(s); stop reason {report.stop_reason.replace('_', ' ')}. The change criterion is not an error bound.")
    return [solve, equilibrium, refinement,
        ("Physical validation", "UNKNOWN", "No material-test, component-test, or correlation evidence is linked to this result.")]
