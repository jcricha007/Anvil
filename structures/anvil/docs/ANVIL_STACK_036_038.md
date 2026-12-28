# ANVIL 036-038 stack qualification

Merge order: 036A time-resolution core (#331), 036B workbench (#332), 036C evidence reports (#335), 037A harmonic foundation (#336), then 038 joint sensitivity. Each PR targets its predecessor. The user controls all merges. After merging a predecessor, retarget its successor to main and confirm the diff before continuing.

## One Windows test

Use a clean checkout of the final stack tip, with Python 3.12 and CalculiX 2.23 installed. From `structures/anvil`:

```powershell
powershell.exe -NoProfile -File .\scripts\Test-AnvilUpgradeStack.ps1
```

The known per-user CalculiX 2.23 installation is detected. Otherwise supply `-CalculiX "C:\path\to\ccx_static.exe"`. Add `-Launch` only when you want the fresh time-study review window to open after all checks; close it to finish the script.

This script creates one fresh Python environment and runs:

1. The entire ordinary suite, recording XML and dependency versions. Optional integrations skipped by that suite are not counted as exercised.
2. Explicit time-study and existing forced-response desktop checks, requiring execution rather than skips.
3. Fresh native eigen regression and pulse/zero time-resolution qualification.
4. Checked time-study CSV and Markdown evidence export.
5. Harmonic reconstruction checks using the newly produced native eigenbasis and an independent modal-selective analytical reference. This does not execute a native harmonic solver.
6. Eighteen fresh native runs for the combined mode-count/time-resolution pulse and zero grids, followed by checked reopen and CSV export.

The source commit and clean ANVIL status are checked before and after. Evidence is retained under a unique `runs/verify-stack-036-038-*` directory, including `stack-validation-summary.json`, child summaries, logs, XML, native archives and exported reports. No source edits, dependency updates or branch switches should occur during a qualification run.

## Reading the result

`execution_and_regression_checks_passed` means the specified software/execution checks completed. Read `joint_pulse_criteria_met` separately: a valid executed study may fail its declared sensitivity thresholds. The script warns if this occurs and never silently relaxes limits. Failures stop the script and preserve diagnostics. There is no automatic solver retry or merge.

The harmonic feature is a developer API for analytical reconstruction from checked native eigenpairs, without harmonic stress, cycle maxima or native harmonic execution. Joint sensitivity currently has API/CLI access, not a new desktop panel. Neither feature establishes physical validation, mesh convergence or continuous-frequency/time peak bounds.
