# ANVIL 022 — nonlinear desktop authoring and execution

Version 0.22.0 connects the existing 020 solver and 021 checked review to the
editable 3D workbench. It adds no native solver, new formulation, contact law,
or physical qualification envelope.

## Desktop workflow

1. Open/import a supported C3D10 volume model or mesh a selected CAD body.
2. Assign material, supports and nonzero **total vector forces**. The nonlinear
   contract rejects pressure/follower loads; do not substitute pressure silently.
3. Under **5 Analysis and mode shapes**, choose **Nonlinear static**.
4. Under **6 Nonlinear static settings**, set initial/minimum/maximum load
   increments, maximum increment count and native timeout. An empty curve is
   elastic. For isotropic plasticity, add at least two points of **true yield
   stress in Pa / equivalent plastic strain**, starting at zero plastic strain.
   These are not engineering stress/total strain values. No material curve is
   assumed for the user.
5. Use **Save model** or **Export CalculiX input** under **3 Solve and files**.
   The saved request includes mesh, material, supports, forces, hardening and
   stepping settings. Reopening it restores those values without solving.
6. Select CalculiX 2.23 in **Solve and files**, then **Solve selected analysis**
   or **Solve nonlinear static**. The latter explicitly selects nonlinear mode.
   Editable controls are disabled while the shared native service runs in the
   background. **Cancel active job** and closing the workbench request process
   cancellation and wait for the worker's bounded cleanup.
7. On success, the 021 increment dialog opens after the full checked-archive
   reader has reproduced the native fields and checks. Review increments,
   attempts/cutbacks and native diagnostics; export all increments CSV or one
   increment VTU. Raw failed/partial runs remain outside checked-result review.

Load factor is pseudo-time. The main viewport shows the reference mesh; nonlinear
spatial contours remain the next increment. Saved requests are editable inputs;
checked run folders are immutable evidence. **Open checked run** recognizes a
nonlinear archive and reviews it independently without replacing the active
editable model. Linear/eigen and nonlinear exports use their respective routes.

Cancellation can arrive after the solver has already completed. In that case
the verified archive is retained, its location is reported, and the dialog does
not open automatically. An explicit reopen is available. Cancellation during a
native solve preserves the existing diagnostic failure record; it is not a
completed result.

## Local evidence

- Focused nonlinear suite: **61 passed**, including the existing parser/archive
  checks, worker failure routing, real Qt control round-trips, and isolated
  offscreen Qt/VTK workbench routing.
- Full feasible suite: **662 passed, 90 skipped, 752 collected**. The workbench
  routing test was enabled separately in the focused run. Existing native and
  display gates remain skipped in the full headless run.
- PowerShell script syntax parsed without errors; Windows execution remains a user acceptance gate.
- Test process uses Python 3.12.14 on Linux and the declared extras. The initial
  environment lacked `libXft.so.2`; locally extracted system libraries resolved
  that environment failure before the successful run. No application validation
  was relaxed.
- UI worker tests use historical CalculiX-format archives and injected solver
  completion/failure. They exercise real archive replay but do **not** claim a
  live solver run. Offscreen Qt routing is not Windows interactive graphics
  acceptance. The main Qt screenshot cannot establish rendered VTK quality.
- Fresh live CalculiX/MYSTRAN/Elmer, Windows desktop, contact, thermal extension
  and physical application validation were **not run** in this increment.

## Windows verification

Use `scripts/Test-NonlinearWorkflow.ps1` from a checkout of this PR. It creates a
fresh per-run virtual environment and log directory, records the source commit,
runs the focused and full suites, writes JUnit counts and compiles source/tests.
`-DesktopChecks` opts into the new isolated Qt/VTK routing test only. This test
injects historical solver output; it does not start a native analysis.
`-Launch` starts the actual 3D desktop after successful software tests.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\Test-NonlinearWorkflow.ps1 -DesktopChecks -Launch
```

For a deterministic desktop request, open
`tests/fixtures/nonlinear_native/plastic/request.json`. It is a synthetic
benchmark model, not a calibrated production material. Verify the curve and
0.5 increment settings, save/reopen, export input, and inspect `*STEP, NLGEOM`
and `*PLASTIC`. Select your CalculiX 2.23 executable, run, review both accepted
increments, and export outside the run. Test cancellation and closing during a
job; inspect its diagnostic folder. Confirm modal and linear cases still open
and use the correct solver route.

For fresh native mathematical qualification, explicitly pass
`-NativeChecks -CalculiX 'C:\path\to\ccx.exe'` to the script. It runs the
existing `acceptance-nonlinear --require-native` gate; it must report
`benchmarks_passed`. A successful software or archive-replay run is not a
substitute. No GitHub Actions dispatch is needed.

See the [roadmap](ROADMAP_2026-10-28.md) for nonlinear spatial results, contact,
thermal and modal milestones and their acceptance gates.
