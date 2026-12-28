# ANVIL 024 — nonlinear mesh and load-increment sensitivity

Package version: 0.24.0. Builds on ANVIL 023 PR #248, head
`b57728ec2505b9d487f521abaab990c5caca409f`. John confirmed the 023 Windows
visual checks before this increment. No new solver or runtime dependency is added.

Integration note (2026-10-29): #248 merged into main at
`6d672f74953c369427c67283346b4be651748467`. The stacked #253 then merged into
`agent/anvil-023-nonlinear-results` at `350559697e77e4c5db324f08129a5371f74b7ade`,
and [PR #254](https://github.com/Project-Oxcart/Project-Oxcart/pull/254) subsequently
integrated 024 into main at `76a9c9faf9dd539eb2edbd598dd462bed0c20685`. The integration
preserved the tested code from `ca75294d645f3eaccb26455ed89a2fa670f13825`; only acceptance
and integration documentation changed. John reported successful Windows software
and native runs before that merge; the separate manual study-view checklist is
still unconfirmed.

## Delivered behavior

`NonlinearStudyRequest` supports generated Gmsh box/cylinder geometry, one
isotropic material, the existing tension or signed cantilever preset, and the
existing elastic/isotropic-hardening nonlinear model. All native children use
CalculiX 2.23, the existing physical equilibrium checks and archive replay.

The study holds dimensions, material, named supports and total end load fixed:

- The mesh series uses 3–5 sizes, refined by a ratio of 1.1–2, with the finest
  requested increment cap held fixed.
- The increment series uses 3–5 strictly decreasing caps on the same finest
  mesh. Each cap sets both the initial and maximum load increment. CalculiX may
  accept smaller increments through its existing adaptive controls.
- The finest mesh/fine-cap run is shared between the two series. Defaults use
  five unique native solves. The maximum supported combination uses nine.
- Comparisons use the final, verified full-load state. No load-path interpolation
  or synthetic zero state is introduced.

The monitor is the signed displacement averaged with the consistent nodal
end-load weights: `sum(f_i * u_i) / sum(f_i)`, along X for tension or Z for
cantilever loading. It remains tied to the loaded physical face across remeshes,
not a node number. Its polynomial face-average and node-permutation tests are
independent of native solution values.

For each series, the **last two successive changes** must satisfy
`abs(current - previous) <= abs_tol + rel_tol * max(abs(previous), abs(current))`.
The same comparisons must show an actual increase in mesh element count or a
decrease in the maximum **accepted** increment. A requested cap alone is not
proof that the solver used a finer increment schedule.

`completed` means all child solves and checks completed. `passed` means both
series also met these sensitivity criteria. `criteria_not_met` is reviewable
and exportable. Failure or cancellation retains a diagnostic archive but cannot
be opened as a completed study. A timeout applies to each native meshing/solver
process, not the entire multi-process study; cancellation is available between
processes and during native execution.

The checked review has separate mesh/increment plot-tables, actual accepted
increment sizes/counts, displacement changes/limits, and child archive links.
Each child opens in the existing increment/history/spatial review. CSV exports
include both series and source identity. Near-constant plots have a minimum axis
padding to avoid presenting floating-point roundoff as a large trend; tables
retain the numerical samples. Study execution/review leaves the editable model
unchanged. The desktop accepts a prepared study JSON; it does not yet provide a
study request editor or convert arbitrary workbench assignments into studies.

## Archive and scope boundaries

The outer manifest includes every descendant file, including child `run.json`
files. Reopening verifies the complete inventory, request digest, bounded paths,
geometry provenance/dimensions/volume, expected native requests and executable
identity. It then replays native outputs and recomputes the study comparisons.
CSV export and opening a child verify the archive again against the review
snapshot. The budget is 2,000 files, 64 MiB per file and 512 MiB in aggregate.
This is consistency/integrity checking, not a digital signature of authorship.

The tolerance concerns one end-displacement monitor. It is not an error bound,
an asymptotic convergence estimate, or a certification of local stress/plastic
strain. Peak IP stress, plastic strain and minimum physical `det(F)` are reported
as diagnostics. Equal final response can conceal different intermediate paths.
CAD/custom assignments, local refinement, assemblies, contact, instability and
general failure prediction remain outside this study increment.

## Fresh native qualification

Linux x86-64, Python 3.12.14, Gmsh 4.15.2, CalculiX 2.23. The separately installed
executable came from the [official CalculiX distribution](https://www.dhondt.de/),
archive `ccx_2.23.tar.bz2`. Binary SHA-256:
`31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
The executable and its runtime libraries are not vendored or installed by ANVIL.
Native controls follow the [2.23 manual](https://www.dhondt.de/ccx_2.23.pdf),
`*STATIC` and `*STEP`: unit pseudo-time, NLGEOM, bounded adaptive increments.

The acceptance command runs two fresh studies, with three meshes and three
increment caps each. Geometry is 0.06 × 0.03 × 0.02 m; E = 70 GPa, nu = 0.3.
Mesh sizes are 0.025, 0.0166667 and 0.0111111 m; caps are 0.5, 0.25 and 0.125.
Both series use a 0.1% relative displacement tolerance plus 1e-9 m absolute.

- Finite elastic tension uses nominal load `P11 = E/2 * (lambda^3 - lambda)`
  at lambda = 1.1, the homogeneous uniaxial St Venant–Kirchhoff reference.
  Expected end displacement is 0.006 m. The allowed relative strain error is
  1e-4; the fresh fine-mesh result agrees to floating-point precision.
- Plastic tension uses 84 MPa nominal load, yield 70 MPa and hardening slope
  7 GPa. The small-strain reference is `sigma/E + (sigma - sigma_y)/H = 0.0032`.
  It is an approximation at finite deformation, with a 1.5% relative strain
  acceptance limit and a nonzero plastic-strain check.
- A separate native cylindrical cantilever test verifies signed end response,
  curved geometry and both refinement criteria at a 5% displacement tolerance.
  It is a workflow/sensitivity test, not an independent analytical bending
  benchmark for the short cylinder.

Native tests also reject altered native output, nested manifests, request caps,
derived summaries, missing inventory entries, path escapes and extra files.
They exercise checked CSV, stale snapshot rejection and reviewable unmet criteria.

The final CLI qualification returned `benchmarks_passed`. Elastic strain was
0.09999999999999999 (relative error 9.99e-16); plastic strain was 0.00323824
(1.195% above the approximate 0.0032 reference, within the 1.5% gate). Both
studies met their mesh and increment sensitivity criteria with five native
solves each. These high-strain elastic and simple hardening materials are
verification inputs, not design allowables.

## Local software validation

- Focused nonlinear workflow/review/results/study checks, including Qt routing:
  **116 passed**.
- Full default suite: **715 passed / 103 skipped / 818 collected**. Native and
  display gates stay opt-in; skipped tests are not counted as passed.
- Fresh native study plus existing nonlinear solver tests: **17 passed**.
- Compileall and whitespace checks passed. All three PowerShell entry points
  parsed without syntax errors; this is not Windows execution.
- The Qt study review was visually inspected with fresh native data. Offscreen
  Qt/VTK tests verify routing/actors, not 3D rendering on this host. John's 023
  Windows visuals remain separate evidence; 024 manual study visuals are pending.
  The subsequent Windows software/native confirmation is recorded below.

## Commands and Windows acceptance

From `structures/anvil` in an environment with the existing extras:

```text
python -m anvil schema nonlinear-study
python -m anvil run-nonlinear-study examples/nonlinear-study-elastic.json --output runs --executable PATH_TO_CCX
python -m anvil inspect-nonlinear-study PATH_TO_STUDY
python -m anvil.nonlinear_study_ui PATH_TO_STUDY
python -m anvil export-nonlinear-study-csv PATH_TO_STUDY --output exports
python -m anvil acceptance-nonlinear-studies --require-native --executable PATH_TO_CCX --output runs
```

`run-nonlinear-study` returns 0 when criteria are met and 2 when they are not
met or the run fails; its JSON status distinguishes those outcomes. Optional
acceptance without an available binary reports `native_unavailable`; requiring
native qualification makes that a failing exit code.

From the repository root on Windows:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\structures\anvil\scripts\Test-NonlinearStudies.ps1 -DesktopChecks -NativeChecks -CalculiX 'C:\path\to\ccx_2.23.exe' -Launch
```

The wrapper creates a fresh Python 3.12 environment, runs focused/full software
checks, optional desktop routing, compileall and the existing plus new native
acceptance commands. It records commit/status, versions, logs, JUnit and
`validation-summary.json`. Existing 022/023 entry points retain their defaults.
Native status and study-native status are distinct. `-Launch` opens the fresh
elastic study after a successful native gate; without `-NativeChecks`, it opens
the ordinary 3D workbench. No live qualification is implied by software-only
checks. The script never downloads a native executable.

1. In the study review, switch mesh/increment series and click plot samples and
   table rows. Check the three levels, final displacement, accepted increment
   sizes/counts and the two criteria statuses.
2. Open a selected child, inspect its response history and 3D increments, then
   return to the study. Export CSV outside the source archive and reopen it.
3. From the workbench File menu, run the prepared plastic study JSON. Confirm
   the workbench stays responsive and its current model is unchanged. In a
   separate run, cancel during native execution and confirm diagnostics remain
   without presenting a completed study.

Windows update (2026-10-29): John reported all runs completed successfully after
running the verification script with `-DesktopChecks -NativeChecks -Launch`.
The Windows executable was the official package's `ccx_static.exe`, installed
under `%LOCALAPPDATA%\Programs\CalculiX-2.23\calculix_2.23_4win`; its version
output was confirmed as 2.23. This is user-reported software/native acceptance;
the Windows summary, JUnit counts and individual study results have not been
independently inspected here. The separate 024 manual study/child-view checklist
above has not yet been confirmed. Share the summary, JUnit and top-level logs
if review is needed; the generated venv is not needed in the evidence bundle.
