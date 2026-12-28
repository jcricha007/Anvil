# ANVIL 053: native MOOSE field and flux mesh study

The steady 1D constant-source benchmark has exact finite-element nodal temperatures
on every uniform mesh. A near-zero nodal error therefore cannot establish accuracy
between nodes. This increment runs two to five real MOOSE meshes, doubling the
number of elements at each level, and measures the errors of the interpolated
linear temperature and its piecewise-constant recovered heat flux.

## Use

From the ANVIL directory on Windows, using the existing isolated WSL installation:

```powershell
.\scripts\Run-MooseMeshStudy.ps1
```

The launcher accepts the same executable, interpreter, distribution, output,
request and per-solve timeout parameters as the existing MOOSE launcher. It does
not install packages, change PATH, or modify the Kratos/FEniCS/preCICE runtimes.

```text
python -m anvil solve-moose-mesh-study examples/moose-mesh-study.json --executable /path/to/moose-opt --output runs
python -m anvil inspect-moose-mesh-study /path/to/study
```

The request contains `case` (the existing MOOSE conduction request) and `levels`.
The case's element count is the coarsest mesh. There are 2 to 5 levels and no more
than 1000 elements on the finest mesh. Timeout is 1 to 600 seconds per solve,
not a whole-study wall-clock deadline. API entry points are
`solve_moose_mesh_study` and `inspect_moose_mesh_study` in `anvil.moose_study`.

## Numerical meaning

Each level first passes the existing native completion, equilibrium, analytical
nodal and heat-balance checks. Three-point Gaussian quadrature integrates the
squared error against the analytical quadratic temperature and linear heat flux.
The reported errors are RMS over bar length, in kelvin and W/m2. Heat flux is
recovered from native nodal temperature gradients, not claimed as an independent
native flux output. For source q, conductivity k and element length h, the exact
RMS errors are q*h^2/(k*sqrt(120)) and q*h/sqrt(12). Expected observed orders are
2 for temperature and 1 for flux. All adjacent pairs must be within 0.05 of those
orders to set `convergence_qualified=true`.

Errors at or below a scale-aware 1e-10 floor yield null observed rates and
`roundoff_limited`, never a convergence qualification. This includes the exact
zero-source linear solution. A completed study remains inspectable when rates
are unresolved or fail; `completed` is distinct from `convergence_qualified`.
CLI exit zero means execution/replay succeeded, not that convergence was qualified.

## Evidence and limitations

A fresh parent archive retains the request, summary and child native runs.
Parent inventory hashes bind artifacts, explicit child report hashes bind the
otherwise excluded child `run.json` files, and replay independently checks every
child and recomputes all errors/rates. Invalid paths, changed physics/mesh,
duplicate children, failed solves and altered summaries are rejected. Failed
execution retains a failed parent archive. Checksums provide consistency, not
protection against deliberate wholesale forgery.

This qualifies only uniform 1D steady constant-conductivity, constant-source
conduction under prescribed endpoint temperatures. It is not general MOOSE
multiphysics, a transient/nonlinear/3D study, mechanical coupling, or general mesh
independence. No new UI or solver installation is included. No PR is merged.

## Verified on 2026-11-11

Code commit `14bd9dde2feae95b13ad0454df10fed0506e67d1`:

- Final native WSL MOOSE focused suite: **52 passed**, zero skips (25.19 s).
  Includes three real three-mesh studies, original native conduction cases,
  replay/tampering and failed/partial-progress retention.
- Windows focused suite: **45 passed, 7 skipped**. Six native-only tests require
  WSL MOOSE and one link test requires Windows symlink privileges.
- Real Windows launcher completed the 5/10/20-element study. Temperature RMS
  errors: 0.0365148372, 0.00912870929, 0.00228217732 K. Recovered flux RMS errors:
  5.77350269, 2.88675135, 1.44337567 W/m2. Observed orders were 2 and 1.
- Complete Windows host suite with separate native Kratos enabled:
  **1,635 passed, 133 skipped, zero failures/errors**, 1,768 total, exit zero,
  944.735 s including preflight. All 18 Kratos test cases ran without skips or
  failures. Source inventory remained unchanged; tested source was clean at start.
- Independent read-only review found no remaining blocking findings after bounded
  child-report replay and extra negative/failure coverage were incorporated.

`ANVIL_053_NATIVE_RESULTS.json` records numerical results and the native archive.
`ANVIL_053_WINDOWS_RESULTS.json` records aggregate counts, every skip reason and
hashes of retained evidence. Full local evidence is under
`runs/regression-053-qualified`. Skipped optional/native/desktop tests remain
unqualified. This is not GUI visual acceptance or an all-native-suite pass.
