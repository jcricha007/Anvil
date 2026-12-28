# ANVIL 035 — forced structural histories

Version 0.35.0 adds native CalculiX 2.23 modal forced response, physical-time
review and three-level mode-count studies. It follows merged ANVIL 034 / PR #317.
The retained modal model is checked independently; completing those checks does
not establish mesh independence or capture peaks between stored samples.

## Supported model

- One constrained, straight-sided C3D10 solid with one isotropic linear elastic
  material and explicit density. Existing mesh validity and rigid-mode checks
  apply. The structure starts at rest with homogeneous, stationary supports.
- One spatial dead-force pattern, assembled from nodal forces and consistent
  surface total-force resultants. A dimensionless scalar history multiplies the
  entire pattern. Loading constrained DOFs and pressure/follower loads are refused.
- Uniform sample interval and a load factor at every sample, including time zero;
  the force interpolates linearly between samples. A nonzero first value is a
  force step applied to an initially resting structure.
- 1–20 retained modes and one constant modal damping ratio from 0 through 0.5.
  This is a damping ratio for each retained mode, not a Rayleigh coefficient.
- 2–300 increments, at most 60,000 element-frames and 100 seconds total duration.
  The independent energy quadrature also refuses excessively coarse spacing
  relative to the retained modal frequencies.

No base excitation, prescribed support motion, initial displacement/velocity,
prestress, plasticity, contact, finite-deformation dynamics, thermal coupling,
multi-material assembly, independent load channels, frequency sweep or general
direct integration is enabled by this contract. Linear strain assumptions remain
the user's modeling responsibility; a passing numerical audit does not qualify
large-amplitude motion.

## Native stages and independent checks

Each fresh response uses one unchanged CalculiX executable for three stages:

1. Constrained natural modes with `*FREQUENCY, STORAGE=YES`.
2. Independent native stiffness and consistent-mass matrix export.
3. `*MODAL DYNAMIC`, reusing the exact binary `.eig` from stage 1, with
   `*MODAL DAMPING`, `*AMPLITUDE` and the assembled `*CLOAD` pattern.

The default fixed-increment behavior is used. Explicit `DIRECT` and
`DIRECT=YES` parameters produced an unrecognized-parameter warning in the
qualified 2.23 executable and are not emitted. Every requested timestamp is
checked in both DAT and FRD rather than inferred from the input alone. Numeric
deck data use 13 significant digits to fit the native 20-character fields.

The basis retains the existing eigenpair, stiffness, orthogonality and
participation audits. Checked native shapes are independently mass-normalized.
For each retained mode, the reference equation is

`q'' + 2 ζ ω q' + ω² q = (φᵀ f) a(t)`.

The reference integrates each linear segment analytically. Independent 12-point
Gauss integration, subdivided to at most half a highest-mode period per interval,
accumulates external work and viscous loss. Native displacement and velocity are
compared with that reference; native energies are recomputed from `uᵀKu/2` and
`vᵀMv/2`. Work and damping loss are labeled reference quantities because the
native output does not supply them directly.

| Check | Limit |
| --- | --- |
| Displacement and velocity, normalized by the complete history's respective component scale | 3e-4 |
| Native integration-point stress versus `C B u`, after propagated printed-data uncertainty | 2e-4 of the history's stress component scale |
| Native mechanical energy plus reference damping loss versus reference work | 5e-4 of the energy/work scale |
| Fixed displacement and velocity | 1e-10 of their respective scales |
| Independent modal reference work balance | 1e-8 of the energy/work scale |

CalculiX DAT vectors have seven significant digits. Differentiating their rounded
values can amplify uncertainty when small bending strains subtract much larger
rotations. Half of each printed last digit is propagated through `abs(B)` and
`abs(C)`; native stress printing uncertainty is added componentwise. Only the
remaining stress discrepancy enters the physical check. Raw maximum discrepancy
and the propagated maximum printing bound remain in each frame.

Archives retain all three native stages, exact request and executable identities,
DAT/FRD vectors, every integration-point stress and all checks. Replay verifies
the entire file inventory, generated inputs, completion/version logs, copied
`.eig`, native field order, IDs, timestamps, topology and regenerated results.
Failed, cancelled or incomplete responses cannot enter normal review/export.
Exports bind the reviewed inventory and refuse changes made since review.

Cross-platform replay allows two explicit numerical effects: reconstructed
CLOAD entries may differ at 1e-12 of the force scale due to cancelling quadratic
face quadrature; the diagnostic stress subtraction may differ within 128 Float64
eps times its verified absolute operand scale. Other input bytes remain exact,
and these allowances do not relax the response acceptance limits. Portable
replay passed with Haswell, Sandybridge, Prescott and SkylakeX OpenBLAS kernels.

## Sampling and mode-count studies

The example uses a 0.25 × 0.03 × 0.02 m cantilever, E = 70 GPa, nu = 0.3,
rho = 2700 kg/m³, 178 nodes and 71 C3D10 elements generated with Gmsh 4.15.2.
The xmin face is clamped. A -10 N z resultant at xmax rises linearly from zero
to full load at 2 ms, returns to zero at 4 ms, then remains zero through 24 ms.
Sample interval is 0.2 ms and modal damping ratio is 0.02.

| Retained modes | Peak sampled displacement [m] | Peak sampled native IP von Mises [Pa] |
| --- | ---: | ---: |
| 6 | 5.15941e-5 | 1.43000e6 |
| 12 | 5.16156e-5 | 1.42359e6 |
| 20 | 5.16295e-5 | 1.42526e6 |

The study uses the same mesh, material, supports, force history, damping and
solver executable at all three counts. Differences include every nodal
displacement component and integration-point stress component at every sample,
normalized by the finest-count history scale. The final 12→20 comparison gives
0.0390741% displacement change and 1.42704% stress change, below the default 2%
and 5% limits. Only the final adjacent comparison determines `criteria_met`;
both adjacent comparisons are preserved for review.

A completed study that misses its limits remains reviewable/exportable with
`criteria_not_met`; an interrupted study does not. The run command returns a
nonzero exit code when the sensitivity criteria are unmet. Inspection succeeds
for either complete status and prints its actual `passed` value.

Exact integration of a piecewise-linear load does **not** make sparse output
samples sufficient to find the continuous-time maximum. The UI reports samples
per highest-mode period, including low values. Refine the input/output history
while preserving the intended force function when investigating temporal peaks.
The mode-count study is not a time or mesh convergence certificate. Effective
translation mass fractions are supplementary basis information, not acceptance
of an arbitrary localized force pattern.

## Desktop and CLI

Use **File → Forced structural histories** or **File → Forced-response mode-count
studies**. **Force history from current solid** carries the current material,
mesh, supports, loads and Analysis-panel density/mode-count/timeout into the
request. Review the editable JSON history and damping before solving. Changing
request text invalidates previous review until the request/archive is loaded
again; background results must match the submitted request identity.

Select a physical time in the history table, then **Open selected time in 3D**.
Choose displacement, z displacement, speed or native integration-point von
Mises. Stress markers and probes use unsmoothed native IP values. Deformation
exaggeration changes displayed positions only; the probe still reports physical
values. Colors rescale at each selected time. Histories include a selected-node
displacement plot and the mechanical-plus-dissipated/work comparison.

CSV exports carry physical times, energies and sampled extrema. A selected-step
VTU contains the undeformed reference mesh, native nodal displacement/velocity,
all four native IP stress tensors and von Mises values per element, physical
time and request digest. Study CSV includes both adjacent changes and limits.
Choose new export paths outside the immutable archive.

```powershell
python -m anvil solve-forced-response examples/forced-response.json --executable C:\path\ccx_static.exe
python -m anvil run-forced-mode-study examples/forced-mode-study.json --executable C:\path\ccx_static.exe
python -m anvil inspect-forced-response <response-folder>
python -m anvil inspect-forced-mode-study <study-folder>
python -m anvil export-forced-csv <response-folder> --output response.csv
python -m anvil export-forced-vtu <response-folder> --step 20 --output time-4ms.vtu
python -m anvil export-forced-mode-csv <study-folder> --output mode-study.csv
python -m anvil export-forced-input examples/forced-response.json
python -m anvil schema forced-response
python -m anvil schema forced-mode-study
```

Export-only decks are not a solver result or qualification record.

## Validation evidence and Windows gate

Fresh CalculiX 2.23 acceptance covers zero response, damped pulse decay, undamped
free-energy conservation, force doubling, halved sample spacing for the same
piecewise-linear force, undamped/damped first-mode step response and a three-child
mode-count study: eight benchmark groups, ten response solves and thirty native
stages. First-mode loading uses `f = M φ`, compared against a separate closed-form
step expression. Displacement errors are 9.57e-7 undamped and 6.74e-7 at 5%
damping. Force doubling differs by 3.88e-7; common-time displacement after sample
halving agrees at native printed precision. Existing fresh eigen/buckling
refinement and scaling acceptance also passes.

Local software validation: **1,241 passed / 139 skipped** in the full suite,
**50 passed / 1 native-gated skip** in the final focused rerun, and **1 passed**
in the explicit Qt gate. The native batch also passes with Python optimization
enabled; benchmark checks do not depend on removable Python assertions.

Software coverage includes contracts, exact oscillator comparisons against an
independent matrix exponential, work quadrature, printed uncertainty propagation,
archive/field/input mutations, incomplete and mixed-solver studies, stale exports,
cancellation and short Windows-style native staging. Qt acceptance exercises
actual controls, time-selected VTK data, stress probes, physical versus display
coordinates, CSV/VTU, study-child routing and current-workbench density transfer.
Linux offscreen desktop checks and portable archives are checked separately from
live Windows graphics and native acceptance, which remain pending user review.

From `structures\anvil` in the isolated review checkout:

```powershell
& .\scripts\Test-ForcedDynamics.ps1 -DesktopChecks -NativeChecks -Launch
```

The script creates a fresh Python 3.12 environment, records source/dependencies,
runs the full suite and mandatory non-skipped desktop check, qualifies the old
native eigen workflow and new forced responses, reopens the native response and
study, exports CSV and step-20 VTU, then opens the fresh 6-mode pulse history.
It discovers a unique CalculiX 2.23 binary from the explicit `-CalculiX` argument,
`ANVIL_CALCULIX_EXECUTABLE`, PATH or the known LocalAppData installation. Supply
`-CalculiX 'C:\path\ccx_static.exe'` if discovery is ambiguous.

Evidence and `validation-summary.json` stay under `runs\verify-035-*`. The script
restores the caller's acceptance environment and prints the full inner desktop
failure if that gate fails. No GitHub Actions are dispatched.

1. In the fresh review, confirm 120 frames ending at 0.024 s. Inspect 0.004 s
   and later free decay; the energy/work curves should overlay.
2. Select a time and open it in 3D. Change field, time and display scale; inspect
   a native integration-point stress probe.
3. Open the study path printed by the script. Confirm 6/12/20 modes and
   `criteria_met`, review a selected child and export its history.
4. Close the review to let the validation script finish and print its evidence.

Without `-NativeChecks`, launch opens the clearly identified compact recorded
2/4/6-mode fixture (0.06 m long, eight steps through 0.2 ms), not the full fresh
cantilever benchmark.

## Next work and primary sources

The first forced-dynamics track now has a bounded native workflow. Frequency
response and peak-resolution studies, general direct integration, base motion,
multiple load histories and transient thermoelasticity require separate
contracts and analytical/native qualification. Broader contact, thermal
properties and material/interchange milestones remain in the resource roadmap.

- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf): `*FREQUENCY`,
  `*MODAL DYNAMIC`, `*MODAL DAMPING`, `*AMPLITUDE`, `*NODE PRINT`, `*EL PRINT`.
- [Official CalculiX distribution](https://www.dhondt.de/ov_calcu.htm).
- [Official CalculiX source](https://github.com/Dhondtguido/CalculiX).

This milestone reuses the existing native solver, NumPy, SciPy, Gmsh and Qt/VTK
stack. No new solver dependency or third-party source is imported.
