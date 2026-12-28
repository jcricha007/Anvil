# ANVIL 028 — checked modal participation and mesh tracking

Version 0.28.0 adds translational participation, effective mass, cumulative mass
fractions and mass-normalized mode export to the existing CalculiX 2.23 modal
workflow. A prepared box study generates three to five meshes, solves native
eigenpairs, tracks modes or repeated-mode subspaces, and reports whether the last
two changes meet the requested frequency and mass-fraction limits.

ANVIL 027 was accepted on John's Windows desktop and PR #272 merged on
2026-10-31. PR #292 merged on 2026-11-01 at `e3d6ab86cfdaabf91bd328dc6840f1986ebd51c5`. John's Windows run reached the native study launch at head `e80d98c38fd71286e8509a1625c506f49517492f`. Screenshots show criteria met, 0.81 kg physical mass, first frequencies 66.02737 / 98.81057 Hz and passing native participation checks. John confirmed both mode animations, fixed supports, amplitude/frequency independence and successful VTU export before merging. Exact Windows pytest counts, square-study manual review, CSV export and reopen were not separately supplied; those should not be inferred from the confirmations.

## Participation convention and units

The native `.dof` map defines the free coordinates. For a unit-peak vector
`phi`, the exported consistent mass matrix `M_ff`, and a unit global translation
`R_f`, ANVIL computes:

| Quantity | Definition | Units |
| --- | --- | --- |
| Unit-peak generalized mass | `m = phi^T M_ff phi` | kg |
| Mass-normalized vector | `psi = phi / sqrt(m)` | kg^-1/2 |
| Mass-normalized participation | `P = psi^T M_ff R_f` | sqrt(kg) |
| Effective mass | `P^2` | kg |
| Free-DOF reference mass | `R_f^T M_ff R_f` | kg |
| Captured fraction | cumulative `P^2 / reference_mass` | dimensionless |

`R_f` has value one on the free DOFs of the selected axis. Its constrained
components are zero. These quantities reproduce CalculiX's translational DAT
tables. This is a **free-DOF translation convention**; it omits the `M_fc R_c`
term of full-body base acceleration. The physical mesh mass `rho * volume`
appears separately. Fractions must not be interpreted as a percentage of that
physical mass or as a base-excitation response qualification.
Physical mesh mass retains the existing element-volume quadrature; it is exact
for the straight-sided geometry used in these studies.

An axis with no free translational DOFs has reference mass zero. CalculiX 2.23
prints a fraction of one in that situation. ANVIL checks that native convention
but reports an undefined fraction: JSON `null`, blank CSV, an em dash in the
table, and NaN field metadata in VTU with `active_translation_xyz = 0`.
Its effective mass remains zero. Rotational participation is outside 028's scope.

Arbitrary mode signs change participation signs but leave effective masses
unchanged. Shapes retain dimensionless unit-peak display normalization. VTU
additionally contains `mass_normalized_mode_kg_minus_half`; neither vector is a
predicted physical displacement. Animation and display amplitude change only the
display geometry. No forcing, damping or dynamic response is solved here.

The native participation factors, per-mode effective masses, reference masses,
total effective masses and captured fractions are independently recomputed and
compared. A `2e-5` scaled limit accommodates native DAT printing precision;
near-zero components are scaled by directional reference mass, not divided by
their own nearly zero values. Existing eigenpair/FRD/deck checks remain intact.
Old schema-1.0 native archives remain readable; participation is derived after
their original result replay rather than retroactively rewriting their results.

## Mode tracking and sensitivity criteria

The first study scope is a generated, straight-sided C3D10 box, homogeneous
linear elastic material and density, and a fully clamped xmin face. No loads or
preload are present. Every level binds the same dimensions, material, supports, density and solve controls to the meshing request and checked native child.
Arbitrary CAD, curved elements, assembly modes and free-free modes require their
own qualification.

Coarse modes are evaluated at fine nodes with the ten quadratic tetrahedral
shape functions. Every fine point must lie inside a coarse element; no nearest
node copying or extrapolation is allowed. The fine native `M_ff` defines the
common inner product. Single-mode matching uses mass-weighted MAC. Frequency
clusters use the smallest squared principal-angle cosine between mass-orthonormal
subspaces. A repeated pair can rotate or exchange signs without being assigned
false individual identities. Its effective masses are summed for comparison.

Clusters join consecutive frequencies whose relative gap is at most the
requested threshold (default 2%). A global one-to-one assignment maximizes the
sum of subspace correlations, subject to equal cluster dimensions. The margin
is the difference from the best alternative valid assignment, capped at one.
Default acceptance requires correlation at least 0.95 and assignment margin at
least 0.05. An observed upper neighbouring cluster closes a candidate band; the
final computed cluster is never assumed complete. Guard modes provide those
neighbours. A requested cutoff that splits a cluster, insufficient guard modes,
changed cluster multiplicity or weak/ambiguous matching yields **criteria not
met**, with a reviewable completed study.

The default study tracks four modes and computes two additional guard modes
(maximum total: 20). Every mesh must have more elements than its predecessor.
Tracking must remain resolved throughout the series. For both final transitions,
each tracked mode/cluster must satisfy:

- Maximum relative change in its sorted frequency spectrum at most 2%.
- Maximum absolute change in its combined directional effective-mass fractions
  at most 0.02 (two percentage points).

Cluster spectra are compared as sorted sets, without claiming individual shape
identity inside a repeated cluster. The exact thresholds are saved in the
request and shown in the review. `criteria_met` is evidence about these monitors
on this sequence, not an FE error estimate or general convergence certificate.
Captured mass likewise has no automatic 80%/90% pass threshold.

The study archive covers every child manifest and native file, is bounded by
the existing aggregate artifact budgets, and rejects unsafe paths, symlinks,
missing/unlisted files, mixed solver executables, changed child requests and
nonreproducible comparisons. Review/export replays all children. Cancellation
retains completed diagnostics; failed or partial studies cannot open as complete.
Exports and child review verify that the archive still matches the review snapshot.

## Entry points

Headless study execution needs `.[modal]` plus the CalculiX 2.23 executable.
`.[workbench3d]` includes the same SciPy/Gmsh dependencies and Qt/VTK review.
ANVIL performs no FE eigensolve in Python; small Gram-matrix decompositions and
linear assignment are only used to compare native mode subspaces.

```powershell
python -m anvil modal-study-request --output my-modal-study.json
python -m anvil run-modal-study examples/modal-study-cantilever.json --output runs
python -m anvil inspect-modal-study <study-folder>
python -m anvil export-modal-study-csv <study-folder> --output exports
python -m anvil.modal_ui --study <study-folder>
python -m anvil.modal_ui <checked-eigen-folder>
```

Use `--executable` or `ANVIL_CALCULIX_EXECUTABLE` for the native binary.
`examples/modal-study-square.json` exercises paired bending eigenspaces.
The existing `inspect-eigen-run`, `export-eigen-csv` and `export-eigen-vtu`
commands now include participation. CSV exports retain existing mode/shape
files and add the participation table plus its JSON units/convention/checks.
Study CSV exports contain participation at every level, tracking comparisons,
and a manifest with thresholds, complete results and unresolved-match reasons.
The run command returns success for a completed `criteria_not_met` study;
inspect its explicit status. Native acceptance requires all benchmark criteria.

In the 3D workbench, the File menu can run/open a prepared modal mesh study.
The Analysis panel and File menu expose modal mass review for a checked modal
run. The study dialog selects mesh levels, compares transitions, opens their
mass tables or animated shapes, and exports checked CSV.

## Local qualification

`acceptance-modal-studies --require-native` performs seven fresh native solves:
three rectangular cantilever meshes, three square cantilever meshes and a
fourfold-density repeat on the finest rectangular mesh. Every solve includes a
native eigenanalysis and a separate matrix-export stage. Both beam studies also
compare the first bending pair with the slender Euler–Bernoulli limit and its
combined physical-mass fraction (approximately 0.613076 in each transverse axis).

The 2026-11-01 Linux run passed both study criteria. Minimum tracking correlation
was 0.999967 for the rectangular beam and 0.999872 for the square beam. Maximum
first-pair frequency differences from the beam limit were 0.343% and 0.264%.
Fourfold density halved frequency within `3.51e-7` relative and quadrupled
effective mass within `1.91e-8` of reference mass.

Recorded native fixtures cover a three-mesh square box and a modal run with
fully restrained X/Y axes. Their native bytes and manifests are preserved in
ZIP files for platform-independent replay. Tests cover exact quadratic
interpolation, node permutation, sign/scale invariance, rotated repeated
subspaces, global assignment and ambiguity, cluster cutoffs, native table
tampering, child identity, inventory bounds, cancellation, exports and real
Qt/VTK routing. See [fixture provenance](../tests/fixtures/modal_study_native/README.md).

Final local verification (Python 3.12.14 / Linux):

- Full suite: **973 passed / 120 skipped / 1093 collected**, zero failures.
- Focused modal/eigen suite with Qt/VTK routing and offscreen rendering:
  **96 passed / 6 native-gated skips**.
- Existing fresh native modal/buckling regressions: **5 passed**.
- Seven fresh 028 native references passed; the restrained-axis fixture was
  also generated by a fresh native solve.
- Recorded study replay passed Haswell, Sandybridge, Prescott and Nehalem
  OpenBLAS kernels. The final full suite used one BLAS/OpenMP thread.
- Python compilation, PowerShell syntax parsing, new-module static checks and
  source whitespace checks passed. Review screenshots were inspected.

Windows results must be recorded separately; Linux success does not claim
Windows acceptance.

## Windows gate

From `structures/anvil` at the PR's exact head:

```powershell
& .\scripts\Test-ModalStudies.ps1 -DesktopChecks -NativeChecks -Launch `
    -CalculiX 'C:\Users\YourName\AppData\Local\Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe'
```

The wrapper creates a fresh Python 3.12 environment and records focused/full
JUnit results, desktop routing, source compilation, seven native solves and
`validation-summary.json`. Elmer is not needed for this milestone. Launch opens
the fresh rectangular study; without native checks it opens recorded modal mass
review. No GitHub Actions workflows are changed or dispatched; John merges.

Manual acceptance:

1. Confirm the study reports completed native replay and criteria met. Switch
   both mesh transitions; inspect frequency/mass changes and correlations.
2. Open the finest level's mass table. Physical mass is 0.81 kg for the default
   rectangular beam. The first two frequencies are about 66 and 99 Hz. The
   separately labelled reference masses and cumulative percentages are visible.
3. Open its shapes, select another mode, animate, and change display amplitude.
   Frequencies and effective masses must remain unchanged.
4. Open the square study from the same acceptance folder. The first two bending
   shapes are tracked together as an eigenspace, not as unique individual modes.
5. Export study and modal CSV plus a mode VTU outside the archive. Close/reopen
   the study and repeat child review; all native checks must still reproduce.

Next: qualified prestressed modal analysis from a separately checked equilibrium
state, with an unloaded limit and stress-stiffening references. Broader assembly
connections/contact, transient thermal and forced dynamic response follow their
own physical and Windows acceptance gates.

## Primary references

- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf), Frequency analysis
  and `*FREQUENCY` / `SOLVER=MATRIXSTORAGE`: mass normalization, participation,
  effective mass, sparse native matrix and free-DOF mapping conventions.
- [SciPy linear assignment](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html):
  rectangular one-to-one assignment, used here for cluster matching.
- [SciPy subspace-angle reference](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.subspace_angles.html):
  principal-angle terminology. ANVIL first orthonormalizes with the native mass
  metric and uses the squared singular values of the cross-Gram matrix.
