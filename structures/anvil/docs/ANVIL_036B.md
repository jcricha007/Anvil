# ANVIL 036B: time-resolution workbench and qualification

This PR stacks on ANVIL 036A (#331). Review and merge 036A first; retarget this PR to main after its base merges. Nothing is merged automatically.

## User workflow

In the 3D workbench, choose the forced-response time-resolution study action. Review the prepared request, choose the native solver/output, and solve. The checked archive shows three sample intervals, sampled peak displacement and integration-point von Mises stress, and the final-pair acceptance status. Select a row to open its full child history, including the existing spatial review. CSV export rereads the archive and rejects a changed review snapshot. Editing a request clears stale review; cancellation does not turn partial output into checked evidence.

The CLI adds `run-forced-time-study`, `inspect-forced-time-study`, `export-forced-time-csv` and `acceptance-forced-time`. A study with unmet criteria returns exit code 1 from the run command. Inspection validates the archive and reports status; a valid archive can still have unmet engineering criteria.

The scope is time-resolution sensitivity at fixed mesh, retained modes and load history. Passing does not bound between-sample peaks or establish mesh/modal convergence or physical validation. See ANVIL_036A.md.

## Windows validation

From this branch's `structures/anvil` directory:

```powershell
powershell.exe -NoProfile -File .\scripts\Test-ForcedTimeResolution.ps1 -DesktopChecks -NativeChecks
```

Python 3.12 and CalculiX 2.23 are required. The script finds the established per-user CalculiX installation when unique, or accepts `-CalculiX "C:\path\to\ccx_static.exe"`. It creates a fresh virtual environment, installs package extras, runs the full ordinary suite, explicitly executes the desktop gate without allowing a skip, runs eigen regression and fresh pulse/zero time studies, reopens the pulse archive and exports its CSV. The native gate performs three refinements for each loading case and retains the evidence. No synthetic fixture substitutes for a native solve.

Add `-Launch` to open the newly generated native study after successful checks. Close that review window to finish the script. Evidence and `validation-summary.json` are saved under a unique `runs/verify-036-*` folder. Environment variables are restored when the script finishes or fails.

## Validation boundaries

The ordinary full suite intentionally skips opt-in native and desktop integrations. The explicit desktop and native gates above cover this increment, not every optional solver or external application. UI control tests use synthetic rows solely to verify routing, labels, export selection, stale-state clearing and cancellation; native qualification is a separate gate.
