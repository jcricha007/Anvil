# ANVIL 036A: forced-response time-resolution core

This is the first small PR in ANVIL 036. It adds a Python API and focused tests without changing the desktop, CLI or package version. The follow-on PR will connect the desktop and CLI and provide the Windows validation script.

## Scope

`ForcedTimeStudy` runs the same forced-response request with time-step refinement factors `[1, 2, 4]`. Mesh, materials, retained modes, damping, final time and piecewise-linear load history remain fixed. The default pulse uses 60, 120 and 240 sampled steps. Existing per-run size budgets apply before launching a solver.

Each adjacent pair compares displacement and integration-point stress components at coincident times, plus sampled peak displacement magnitude and von Mises stress. Only the final 2x-to-4x pair determines `criteria_met`; the first comparison remains diagnostic. Criteria use absolute-plus-relative tolerances with a global component scale. The reported normalized `relative` value has an absolute floor near zero.

Passing does not establish mesh convergence, retained-mode convergence, physical validation or a bound on peaks between samples.

## Python API

```python
from anvil.forced_time_studies import (
    default_forced_time_study, run_forced_time_study,
    read_forced_time_study, export_forced_time_csv,
)

plan = default_forced_time_study()
directory = run_forced_time_study(plan, root="runs", executable=r"C:\path\to\ccx.exe")
review = read_forced_time_study(directory)
print(review["report"]["status"])
export_forced_time_csv(directory, "time-resolution.csv")
```

A run needs the same supported CalculiX executable as ANVIL 035. Missing solvers or failed/partial runs do not substitute synthetic results.

## Evidence and replay

The archive retains three native child runs, the study request and derived report. Replay checks the complete inventory and hashes, rereads each native child, verifies the exact refined request and common executable identity, validates timestamps, then recomputes metrics and status. CSV export replays before writing; an optional `expected_report` rejects changes since review. Interrupted and tampered studies are rejected.

## Validation

From `structures/anvil`, using a Python 3.12+ environment with the package test dependencies:

```powershell
python -m pip install -e ".[test]"
python -m pytest tests/test_forced_time_studies.py -q
```

These focused tests use synthetic solver results to exercise orchestration, request validation, comparison, interruption, tampering and export behavior. They are not physical solver validation. Native pulse/zero acceptance was exercised during the larger Windows development effort; its dedicated automated gate and desktop handoff belong to the next PR and must be rerun against that final integration.
