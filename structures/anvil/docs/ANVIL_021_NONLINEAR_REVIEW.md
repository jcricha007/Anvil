# ANVIL 021 — checked nonlinear archive desktop review

The 3D workbench File menu now provides **Review checked nonlinear archive**.
This is a read-only dialog, independent of the current editable model, loads,
geometry, material and linear/eigenanalysis review. Closing or cancelling it
does not replace any of those values. No solver runs when reviewing an archive.

Choose a completed ANVIL 020 nonlinear run directory. The existing
`read_nonlinear_run` gate checks inventory hashes, regenerates the native input,
replays CalculiX output, and checks the stored fields and equilibrium evidence.
Failed, partial, export-only and modified archives are refused; their raw logs
remain available outside this review workflow. This change does not relax that
gate or add a new solver, contact, follower-pressure or failure capability.

The dialog initially selects the last accepted increment. Choose an earlier
increment to inspect:

- Maximum displacement magnitude in metres.
- Maximum **unaveraged integration-point Cauchy von Mises stress** in Pa.
- Maximum equivalent plastic strain and minimum deformation Jacobian.
- Independent relative equilibrium checks for that increment.
- Native attempts/cutbacks and native force/displacement iteration diagnostics.

Load factor is **pseudo-time, not physical time**. Native iteration percentages
are diagnostics, not independent equilibrium checks. A checked archive does not
establish general constitutive accuracy, stability, mesh convergence or fitness
for an engineering application. The original solver warnings remain visible in
the Scope and limitations tab.

**Export all increments CSV** uses the existing complete SI CSV export.
**Export selected increment VTU** uses the selected accepted increment, retaining
the four unaveraged integration-point components, without inventing nodal stress.
Both exports reopen and verify the source, reject destinations inside its immutable
directory, and preserve existing files. A source changed after opening can still
be viewed as the labelled snapshot but cannot be exported as current checked data.

## Verification

From `structures/anvil`, install the normal test and desktop extras in a dedicated
virtual environment, then run:

```powershell
python -m pip install -e ".[test,solidspy,gui,thermal,workbench3d,interchange]"
python -m pytest tests/test_nonlinear_review.py tests/test_nonlinear_review_ui.py tests/test_nonlinear.py -ra
python -m pytest -ra
python -m compileall -q src tests
```

The dialog test runs an isolated offscreen Qt process; it is not Windows native
desktop or VTK viewport acceptance. Existing native solver and display-gated
tests retain their opt-in requirements. No GitHub Actions run is needed.

### Windows checklist

1. Use the supplied SHA-pinned PowerShell script, which creates a separate
   detached worktree and records test exit codes/JUnit counts without modifying
   the development checkout. Review its passed/skipped/not-run report.
2. Launch `anvil-3d` in that test environment.
3. Keep an editable model open. File → Review checked nonlinear archive → select
   `tests/fixtures/nonlinear_native/plastic` for historical replay, or your own
   completed checked native run. Verify 0.5/1.0 load factors in the fixture.
4. Switch increments, inspect both diagnostic tabs, cancel exports, export CSV
   and selected VTU outside the archive, close and reopen. Confirm the active
   model/assignments remain unchanged. A copied, tampered archive must be refused.
5. Native solve validation remains separate: with CalculiX 2.23 configured,
   `python -m anvil acceptance-nonlinear --require-native --output runs` must
   report `benchmarks_passed` before claiming fresh native validation.

Next gap: nonlinear request editing, solve/cancel controls and spatial increment
contours in the editable workbench. They are intentionally not claimed here.
