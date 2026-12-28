# ANVIL 039: checked joint-sensitivity reports

Export a deterministic, human-readable report from a completed 3x3 mode/time study:

```powershell
python -m anvil export-forced-joint-report PATH_TO_STUDY --output NEW_REPORT.md
```

The report identifies all nine children, their request hashes, the study request
and solver executable hashes, physical sample intervals and sampled peaks. It
lists all twelve neighboring edges with error, allowance, scale and units for
each displacement/stress component and sampled-peak check. The four acceptance
edges are explicitly separated from the eight diagnostic edges. All four checks
on all four acceptance edges must pass. A complete study with unmet criteria is
valid evidence and exports successfully with FAIL clearly displayed.

The exporter replays the full archive before creating output. Its Python API,
`anvil.forced_joint_reports.export_forced_joint_report`, accepts an optional
`expected_report` snapshot and rejects stale review state. A new `.md` file
outside the source archive is required; exclusive creation prevents overwrite,
including a file created concurrently. Evidence is never modified.

This is presentation of existing checked evidence, not a new native solve or
new physics qualification. It establishes only the archived local joint
sensitivity, not mesh convergence, global modal convergence, physical validation
or continuous-time peak bounds. Checksums do not establish authorship.

## Windows checks

From `structures/anvil` in this checkout, with the ANVIL test environment active:

```powershell
python -m pytest tests/test_forced_joint_reports.py tests/test_forced_joint_studies.py -q
if ($LASTEXITCODE -ne 0) { throw 'Joint report checks failed.' }
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'ANVIL regression failed.' }
```

Replay a previously qualified native pulse or zero joint archive with the export
command above. No solver executable is needed for replay. The original
`scripts/Test-AnvilUpgradeStack.ps1` remains the separate full native/desktop
qualification workflow; this increment changes neither solver execution nor
numerical tolerances and introduces no GUI control.

## Local Windows validation (2026-11-09)

- Joint-study and report regression: 63 passed, including 15 new report checks.
- Replayed both previously qualified 038 native pulse and zero joint archives;
  exported reports identify nine children and four passing acceptance edges.
  This reuses the retained native evidence, not fresh solver execution.
- Source compilation and `git diff --check` passed.
- Full regression results are recorded in the pull request after completion.
