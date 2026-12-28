# ANVIL 026 — steady 3D thermal solids

Version 0.26.0 solves steady isotropic conduction with Elmer 26.2 on one to eight
conforming bodies. Each body has its own constant conductivity and uniform
volumetric heat source. Exterior faces accept prescribed Kelvin temperature,
signed inward heat flux, or convection to a constant ambient temperature.
Unassigned exterior faces are adiabatic. Perfect interfaces share temperature
degrees of freedom. A temperature or positive convection boundary must fix the
connected model's temperature level; pure-Neumann models are refused.

PR #255 and this increment's PR #263 are merged into main. John's Windows
rerun at `435b976` recorded **867 passed / 95 skipped / zero failures**, followed
by successful desktop/native thermal gates. John confirmed review of the results
before merging #263 on 2026-10-30 (America/New_York). These are the 026 acceptance
results; they are not inferred from earlier 024 checks.

## Physical and archival contract

`SolidThermalCase` uses the existing SI `SolidMesh` with straight-sided quadratic
tetrahedra, an exact element-to-body partition, and declared shared-face
interfaces. Intersecting interfaces and prescribed temperatures at interface
nodes are refused. Each exterior face has at most one condition; conflicting
temperatures at shared boundary nodes are refused. Flux/convection may touch
interface nodes because their contributions are included in body heat recovery.
The `ThermalBarRequest` recipe generates serial rectangular bodies through the
same Gmsh 4.15.2 OCC fragmentation used by 025. General CAD assignment editing is
not part of this increment. Prepared cases may use other valid conforming meshes.

For each body, ANVIL integrates conduction, source and natural-boundary vectors
from native temperature. Interface heat is recovered from the body's residual
`K_body T - source_body - natural_boundary_body` at shared nodes. Removing source
and natural-boundary contributions is necessary; summing conduction terms alone
would misattribute generated or externally supplied heat to the interface.
Prescribed-temperature heat rates come from the remaining constrained residual.
All reported boundary/interface rates are positive **into** the named body.
The flux vector is `q = -k grad(T)` in W/m², recovered at four volume integration
points per element. It is not an Elmer native unaveraged flux output.

Checked results require fixed-temperature agreement, free-node equation balance,
global and per-body heat balance, and nodal action/reaction at every interface.
Temperature error is at most `1e-7 K`. Heat errors use
`1e-8 W + 1e-6 × heat_scale`, where the scale is the largest absolute sum of
integrated source, natural-boundary, reaction or body-conduction contributions.
Every error and its applicable limit are retained. Nodal and recovered IP
temperatures must be finite and within 0–10000 K. Min/max body temperatures are
**nodal** extrema. Conduction dissipation is in W·K, not stored thermal energy.
These are discrete consistency checks; they do not establish arbitrary-mesh
accuracy, qualified material data or real-world thermal performance.

The adapter writes Elmer 510/306 volume/surface elements with verified node
ordering. Native output uses raw uncompressed Float64 VTU: Elmer's ASCII writer
retains only eight significant digits even when `Single Precision` is false.
The bounded reader checks offsets, block sizes, types, coordinates and complete
quadratic connectivity, permitting global node/cell reordering. No VTK library
is required for solving or checked replay. VTK is optional for spatial display
and derived VTU export.

The archive binds every SIF/mesh input byte to the case; stores executable hash,
version/solve diagnostics, native completion and output; and reproduces fields
and checks before reopening or exporting. The `source_commit` field identifies
the adapter's reference Elmer source, not a claim that a user's executable was
built from that commit. The version banner and executable hash identify each
tested runtime. Changed, incomplete, cancelled, oversized or failing archives
cannot be presented as checked results. Exports reverify the review snapshot and
must be outside the source archive. Limits remain 30,000 nodes, 12,000 elements,
64 files, 64 MiB per file and 512 MiB total. Timeout is per native process.

Recovered heat-flux replay allows Float64 roundoff across CPU/library builds.
For each integration-point XYZ vector, its absolute comparison allowance is
`max(1e-12, 64 eps k max(abs(grad(N)).T abs(T - T_first)))` in W/m²,
using the verified mesh, material and native temperatures. The vector scale
accounts for the shared Jacobian inverse: a near-zero transverse component
cannot determine its own roundoff scale. The existing scalar relative
comparison remains `1e-9`. Archived values cannot inflate the allowance.
All other field/report comparisons and every physical acceptance limit above
remain unchanged. Review/export returns recomputed fields, not archived rounding.

## Use

Install the existing `thermal` extra plus `workbench3d` for bar meshing/spatial
review, and `gui` for the desktop. ElmerSolver 26.2 is installed separately.
Select it with `--executable` or `ANVIL_ELMER_EXECUTABLE`. The desktop's thermal
file chooser uses its own Elmer selection, independently of CalculiX. A selected
Windows `bin/ElmerSolver.exe` gets its installation's `ELMER_HOME`, `bin` and
`lib` paths in the child process only. Short native execution folders preserve
nested mesh/VTU diagnostics under long Windows archive paths.

```powershell
python -m anvil schema thermal-bar
python -m anvil schema thermal-solid
python -m anvil mesh-thermal-bar examples/thermal_composite_bar.json --output runs
python -m anvil run-thermal-bar examples/thermal_composite_bar.json --output runs
python -m anvil run-thermal-bar examples/thermal_source_convection.json --output runs
python -m anvil solve-thermal-solid PATH_TO_CASE_JSON --output runs
python -m anvil export-thermal-solid-input PATH_TO_CASE_JSON --output runs
python -m anvil inspect-thermal-solid-run PATH_TO_CHECKED_RUN
python -m anvil export-thermal-solid-csv PATH_TO_CHECKED_RUN --output exports
python -m anvil export-thermal-solid-vtu PATH_TO_CHECKED_RUN --output exports/thermal.vtu
python -m anvil.thermal_solid_review_ui PATH_TO_CHECKED_RUN
```

In the main 3D workbench, choose **File → Run 3D steady thermal request** or
**Review checked 3D thermal results**. Prepared request execution supports
cancellation and preserves the editable structural model. The review contains
body heat budgets, interface and boundary tables, temperature/body/flux fields,
interface-node markers and element/Gauss-point probes. Heat flux samples are
never averaged across material boundaries.

## Native evidence and validation

`acceptance-thermal-solids --require-native` performs seven fresh solves and
checks each against a separate analytical expression, then replays its archive.

| Case | Independent reference |
| --- | --- |
| Composite coarse / fine | Lengths 0.04/0.06 m, conductivities 10/40 W/(m K), area 0.0004 m², end temperatures 400/300 K; heat `80/11 W`, interface temperature `3600/11 K`; 194 → 326 elements |
| Homogeneous slab | Length 0.1 m, k=20 W/(m K), 400→300 K; linear temperature, qx=20000 W/m² |
| Uniform body source | Q=100000 W/m³, k=20, both ends 300 K; quadratic temperature, total generation 4 W; left-interface input +0.4 W after source contributions are removed |
| Positive inward flux | Left end 300 K; right end +10000 W/m² inward; right temperature 350 K, qx=-10000 W/m² |
| Convection-only anchor | Q=100000 W/m³, k=20, h=100 W/(m² K) at both ends, ambient 300 K; end temperatures 350 K, each end rejects 2 W |
| Uniform no-heat limit | Same convection with Q=0; uniform 300 K, zero flux/interface transfer within absolute tolerances |

Linux Elmer 26.2 maximum temperature error across these cases was `2.53e-8 K`,
maximum component flux error `8.09e-6 W/m²`, and maximum interface heat error
`2.94e-10 W`. Acceptance limits are `1e-5 K`, `0.01 W/m²`, and `1e-5 W`.
The coarse/fine cases exactly represent this piecewise affine solution; passing
them is not evidence of convergence for general thermal geometry.

Elmer was built locally from official source commit
`ab1ecf1b846f5f4e577434e6195153e3581304ed`, with executable SHA-256
`9f6627fd89bc66d2b6e1008ba4adbe8c09597d2e7b82139ecb498e74ae65ee13`.
The [native fixture provenance](../tests/fixtures/thermal_solid_native/README.md)
records build/source details and retains the unmodified native evidence.

Validation on Python 3.12.14 / Linux:

- Full suite: **848 passed / 114 skipped / 962 collected**.
- Focused thermal/workspace suite with Qt routing: **82 passed / 3 native-gated skips**.
- Initial 026 thermal and existing assembly/static native gate: **31 passed**, including
  the seven-reference acceptance, a three-body thermal chain through the
  recursive short workspace, pre-cancellation and structural mesher regressions.
  All seven fresh Elmer reference solves were repeated successfully after the
  cross-platform replay correction.
- Independent tests also cover nonzero lateral convection/source contributions
  at shared interface nodes, wrong conductivity/temperature, topology and binary
  corruption, resealed tampering, immutable exports, worker identity, late
  cancellation, close during solve, and process-local Windows runtime paths.
- Cross-platform replay regression uses independent scalar summation and a
  cofactor Jacobian inverse, and rejects corrupted flux, heat budgets and check
  limits even after resealing. All seven benchmark archives also replayed under
  Haswell, Sandybridge, Prescott and Nehalem OpenBLAS kernels. The original reader
  rejected the composite fixture under each kernel despite passing physical
  checks; differences were confined to flux roundoff (up to `1.62e-10 W/m²`).
- Python compile, PowerShell syntax parsing and source whitespace checks pass.
  A checkout with `core.autocrlf=true` reproduced all 13 native fixture files
  byte-for-byte and passed checked replay, including the binary VTU.
  Windows software/native execution and manual results review subsequently passed
  as recorded at the top of this document.

No GitHub Actions workflows are changed or dispatched. Native replay evidence
qualifies the parser; fresh native acceptance qualifies the selected runtime.
John's initial Windows run stopped in focused tests (49 passed, 18 failed,
7 skipped), with every failure originating in the composite fixture replay.
The CPU/library roundoff defect is corrected. The subsequent Windows rerun and
manual review passed, and John merged the tested head as recorded above.

## Windows gate

From a fresh checkout of the 026 PR head in `structures/anvil`:

```powershell
& .\scripts\Test-ThermalSolids.ps1 -DesktopChecks -NativeChecks -Launch
```

The script uses `-Elmer`, an existing `ANVIL_ELMER_EXECUTABLE`, an ElmerSolver on
PATH, or a unique `Program Files\Elmer 26.2*\bin\ElmerSolver.exe` installation.
If needed, pass the selected executable explicitly with `-Elmer`.
It installs a fresh Python 3.12 environment, runs focused/full/desktop suites,
records JUnit and `validation-summary.json`, qualifies the native runtime,
and opens the **fresh coarse composite archive**. Without `-NativeChecks`, it
opens the recorded fixture and does not claim runtime qualification.

Manual review after the script succeeds:

1. Confirm two bodies with conductivities 10 and 40 W/(m K), temperature range
   300–400 K and interface temperature about 327.272727 K. Interface heat into
   left/right should be approximately -7.272727 / +7.272727 W.
2. Open the 3D view; rotate, switch temperature/body/recovered-flux fields,
   highlight interface nodes and change element/Gauss-point probes across bodies.
3. Export CSV and a new VTU outside the archive, close and reopen the result.
   Values must reproduce. Headless widget/actor checks do not establish Windows
   rendering quality.

[027](ANVIL_027_THERMOELASTIC_SOLIDS.md) implements checked same-mesh temperature
transfer and sequential 3D thermal expansion with per-body expansion coefficients
and one common initial reference temperature. Different per-body stress-free states
remain a follow-on. Next extend
modal analysis with effective mass, participation and mode/subspace matching.
Transient heat, radiation, contact resistance, nonlinear conductivity and coupled
thermomechanical solves remain separate milestones; see the [roadmap](ROADMAP_2026-10-28.md).

## Primary implementation references

- [Pinned Elmer element definitions](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/elements.def): 510/306 node order and quadrature.
- [Pinned HeatSolve](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/modules/HeatSolve.F90): volumetric source, flux and convection assembly.
- [Pinned VTU writer](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/modules/ResultOutputSolve/VtuOutputSolver.F90) and [buffered output](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/GeneralUtils.F90): native binary blocks and ASCII precision.
- [Elmer models manual](https://www.nic.funet.fi/index/elmer/doc/ElmerModelsManual.pdf) and [solver manual](https://www.nic.funet.fi/index/elmer/doc/ElmerSolverManual.pdf): general conduction and input conventions. The pinned source above determines exact adapter behavior.
