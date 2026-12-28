# ANVIL 034 — transient thermal histories

ANVIL now solves time-dependent three-dimensional conduction with heat storage,
using the existing Elmer 26.2 installation. Each body has constant conductivity,
density and specific heat. Native temperatures are retained at every requested
time and checked against consistent nodal storage, conduction, boundary heat,
body/interface balance and accumulated energy.

## Supported workflow

- Single solids and 2–8 conforming bodies with explicit perfect thermal
  interfaces, using straight-sided quadratic tetrahedra.
- One uniform initial temperature; Kelvin and SI throughout.
- Piecewise-linear histories for volumetric source, inward surface flux,
  prescribed surface temperature and convection ambient temperature. A positive
  constant convection coefficient is explicit. Omitted surfaces are insulated.
- Fixed, possibly nonuniform timesteps, backward Euler / BDF1, output at every
  requested step. There are 1–80 steps and at most 120,000 element-steps; the
  existing native file and aggregate archive size limits also apply.
- Prepared solid JSON or an independently meshed bar recipe; read-only history
  plots, per-body heat budgets and selectable physical-time 3D temperature,
  body identity and recovered integration-point flux.
- Replay without a solver, checked history CSV and selected-time VTU exports.
- Three-level timestep studies on exactly one mesh. Each base interval is
  divided into 1, 2 and 4 substeps with interpolated values from the same load
  history. A study accepts at most 20 base steps. It compares every nodal
  temperature and total stored energy at **every base time**, not just the end.

The core API is `solve_transient_thermal(TransientThermalCase(...))`.
`run_transient_bar` builds a prepared bar first; `run_timestep_study` builds one
bar mesh and reuses it for all three solves. The bar validates Gmsh version,
geometry, volume, body partition, interfaces and recipe provenance.

## Conservation and integration

The independent check evaluates

`M (T[n] - T[n-1]) / dt + K T[n] = source[n] + boundary[n] + reaction[n]`.

The consistent tetra10 heat-capacity matrix uses exact barycentric monomial
integrals through degree four. Its verification test independently integrates
the matrix using five-point tensor Gauss quadrature on a mapped cube. The
four-point stiffness/flux-recovery rule is not used to integrate heat capacity.

The adapter selects Elmer's **HeatSolveVec / HeatSolver**, with
`Element Integration Points = String "-tetra 64"`, and disables mass lumping.
An exploratory run with the older HeatSolve module and its default 27-point
tetrahedral rule balanced global heat but failed local consistent-storage
checks. That run is rejected. The accepted configuration changes integration,
not the physical acceptance limits or the independent capacity matrix.

Positive heat enters the named body. Interface heat is reconstructed after
subtracting body storage/source/exterior-boundary terms. It must balance across
the shared interface. Global integrated heat excludes internal-interface rates;
each body's integral includes its own interface heat. Stored energy is relative
to the common initial temperature.

Heat-rate limits retain `1e-8 W + 1e-6 × assembled heat scale`; prescribed
temperature tolerance is `1e-7 K`. Integrated energy tolerances accumulate the
per-step heat-rate tolerance times `dt`. Passing accumulated energy cannot mask
a failed local or individual-step check. Recovered flux remains a derivative of
native temperature, rather than an independent native flux output.

Load integration uses right-endpoint values, consistently with backward Euler.
For changing sources this is not the continuous integral of the piecewise-linear
input. Timestep studies expose that approximation. No Richardson estimate, GCI,
general mesh-independence claim or material qualification follows from passing
these checks.

## Examples and expected behavior

[`transient-thermal-bar.json`](../examples/transient-thermal-bar.json) has two
20 mm segments, a 10 × 10 mm cross-section, and 180 C3D10 elements / 401 nodes.
The left material has k = 20 W/(m K), density = 2700 kg/m³ and cp = 900 J/(kg K);
the right has k = 5, density = 7800 and cp = 500. The common initial temperature
is 300 K. The left body heats and then cools through the right-end convection
condition. The native 20-second-step result gives:

| Time | Maximum nodal temperature | Stored energy change |
| --- | ---: | ---: |
| 20 s | 301.374770 K | 7.975057 J |
| 60 s | 303.550789 K | 23.673845 J |
| 200 s | 302.020817 K | 19.819175 J |

[`thermal-timestep-study.json`](../examples/thermal-timestep-study.json) uses
the same geometry/materials with **sustained** left-body heating. This separates
the conduction response from the extra time-integration error of the changing
source in the first example. The 10/20/40-step study meets its predeclared
0.1 K nodal and 1% energy criteria: the final pair changes temperature by
0.03580245 K and energy by 0.375283%. These criteria remain user inputs.

Using the first example's heating/cooling schedule in the study instead produces
`criteria_not_met` for the same criteria: the final pair changes temperature by
0.151311 K and energy by 4.203673%. All three native solves are valid and remain
reviewable/exportable. This is a useful failed-sensitivity case, not a failed
solver or a reason to relabel the result as converged.

## Archive guarantees

Every child replay checks the complete inventory, regenerated input files,
native version/completion, executable identity, PVD timestamp sequence, and all
VTU coordinates/high-order topology. It then recomputes every physical field
and heat budget. Missing, duplicated, reordered or unaccounted timesteps fail.
Study replay also verifies all child requests, identical mesh payloads, original
recipe provenance, one solver executable identity, and reconstructed comparisons.

Cancellation/failure retains incomplete diagnostics and cannot appear as a
completed run or study. A complete study with unmet criteria returns CLI exit 1;
it can still reopen and export. Exports recheck the reviewed snapshot and require
new paths outside the source archive. Checksums establish consistency, not
cryptographic authorship.

## Validation

Local validation on November 6, 2026 completed with **1,191 passed and 137
skipped** in the full default suite. The explicit Qt/VTK transient desktop gate
passed separately. All ten transient native checks (twelve fresh solves) and
all seven existing steady-thermal native benchmarks passed. The full demo,
10/20/40-step study and compact recorded fixture also replayed successfully
under OpenBLAS Haswell, Sandybridge, Prescott and SkylakeX kernels. The
PowerShell script passed parser validation; live Windows acceptance is pending.

The native acceptance command runs twelve fresh Elmer solves across ten named
checks: insulated zero-heat and uniform heating, time-dependent source,
prescribed inward flux, three time resolutions of an analytical ramp-heated
slab, a finer spatial mesh of that slab, the two-material heating/cooling
example, and the three-solve timestep study.

The slab uses a separate Fourier-series continuum reference with both end
temperatures ramping from 300 K. Final maximum temperature errors for 2, 1 and
0.5 second timesteps are approximately 0.440491, 0.226265 and 0.115591 K;
the finer spatial mesh at 0.5 s gives 0.113422 K. Each halving reduces the error;
mesh refinement does not remove the remaining time error. No reference limits
were relaxed: a preliminary 4-second-step benchmark missed the 0.5 K criterion,
so the acceptance sequence was refined to 2/1/0.5 seconds.

Software checks cover exact capacity integration, insulated/local heat checks,
contract limits, schedule refinement, native archive mutation, missing/extra
times, altered fields and energy, solver mixing, criteria-not-met review,
stale exports, cancellation and Windows-style short native workspaces. Qt
acceptance exercises actual time selection, VTK fields/probes, study routing,
plan I/O, CSV/VTU exports, request identity and cancellation. Offscreen Linux
controls are checked separately from live Windows rendering.

## Windows validation

From the isolated PR checkout, run:

```powershell
& .\scripts\Test-TransientThermal.ps1 -DesktopChecks -NativeChecks -Launch
```

The script discovers a unique Elmer 26.2 installation from the environment,
PATH or `Program Files\Elmer 26.2*`. If needed, supply
`-Elmer 'C:\path\to\bin\ElmerSolver.exe'`. It creates a fresh Python 3.12
environment, records source/dependencies, runs the full suite and desktop gate,
runs seven existing steady-thermal regressions and the transient native batch,
reopens and exports both histories and study, then launches the fresh
heating/cooling review. A validation summary and per-command logs remain under
`runs\verify-034-*`. It restores the caller's acceptance environment afterward.

1. In the fresh review, confirm ten timesteps and the values above. Select
   60 s and 200 s; inspect body heat/storage rates and the two overlaid energy
   histories.
2. Open the selected time in 3D. Inspect temperature, recovered flux and shared
   interface nodes; return to the history and choose another physical time.
3. Export CSV and selected-time VTU outside the archive, then reopen the run.
4. Open the study directory printed by the script. Confirm `criteria_met` and
   10/20/40 steps; review a selected child history and export the study CSV.

Without `-NativeChecks`, `-Launch` opens the recorded compact 2/4/8-step fixture,
which spans 10 seconds. It does not represent the full 200-second fresh example.

## Boundaries and next work

This release does not add radiation, temperature-dependent properties, phase
change, nonmatching thermal interfaces, contact resistance, spatially varying
initial temperature, adaptive integration, BDF2, transient thermoelastic
coupling, or forced structural dynamics. Existing steady thermoelastic source
archives retain their separate contract; a transient snapshot is not silently
accepted as a steady source.

Forced dynamics is the next separate physics track. Broader thermal materials
and higher-order time integration need their own analytical/native checks.

## Primary sources

- [Elmer Models Manual, heat equation](https://www.nic.funet.fi/pub/sci/physics/elmer/doc/ElmerModelsManual.pdf).
- [Pinned Elmer 26.2 HeatSolveVec source](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/modules/HeatSolveVec.F90).
- [Pinned integration rules](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/Integration.F90) and
  [GaussPointsAdapt configuration](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/src/SolverUtils.F90).

No additional runtime dependency or third-party source is imported. Validation
used the pinned upstream solver built locally; no GitHub Actions were dispatched.
