# ANVIL 054: Kratos desktop solver

The existing 2D desktop Solver menu now exposes `kratos` alongside SolidsPy and
MYSTRAN. Select **Kratos Python interpreter** to choose a Python executable with
the qualified Kratos 10.4.4 packages. The picker keeps its own session path,
independent of the MYSTRAN executable. Canceling the picker preserves the prior
path. With no picker override, the backend uses `ANVIL_KRATOS_PYTHON`, then the
host Python. No installation, global PATH change, or runtime modification occurs.

Solve and plate/project mesh studies pass the configured Kratos backend to the
existing service and study runners. Busy controls prevent duplicate jobs and
runtime changes mid-job. Results retain Kratos identity through finest-level
selection, ordinary export, and verified reopen. Failed solves show the native
error and runtime guidance; there is no silent SolidsPy fallback. Failed studies
retain completed levels under the existing study failure contract.

## Verification

Windows host Python 3.12 and the separate Kratos 10.4.4 interpreter were used.
The focused real Tk workflow suite passed 27 tests with one existing optional
skip. Genuine native plate and imported-mesh-project lifecycles each completed
a solve, three study levels, finest-result selection, export, and archive reopen.
Additional tests cover independent MYSTRAN/Kratos selection, picker cancellation,
repeated Solve while busy, missing interpreter failure in solve and study, and
recovery by explicitly switching back to SolidsPy.

The source-bound full host regression completed with **1,640 passed, 132 skipped,
zero failures or errors**, including enabled native Kratos checks. Evidence is
retained locally in `runs/anvil-054-host-regression/` (summary, JUnit and log).
Skipped optional solver/Qt/system-permission tests are not qualified by this run.
Visual inspection was attempted, but the computer-use app approval timed out;
no screenshot/layout or interactive pointer acceptance is claimed. Automated Tk
coverage ran on the Windows desktop rather than being skipped for no display.

## Limits

This exposes the existing small-displacement, uniform isotropic plane-stress
TRI3 backend, bounded to 2,000 nodes and 4,000 triangles. It does not add 3D,
nonlinear, contact, general multiphysics, or new Kratos installations. Runtime
paths are session-only, not persisted settings. Existing native diagnostics are
kept under `runs`. This increment does not merge any pull request.
