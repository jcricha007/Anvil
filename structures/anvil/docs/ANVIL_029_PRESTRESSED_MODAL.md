# ANVIL 029 — checked elastic prestressed modal analysis

Version 0.29.0 adds native CalculiX 2.23 modes about a checked geometrically
nonlinear elastic equilibrium. It accepts a prepared request containing the
preload specification, or binds to an existing checked nonlinear archive.
Both routes retain a portable preload archive and independently replay it before
frequency, mass, shape or export review.

## Scope and native sequence

The supported model is one homogeneous isotropic elastic solid with straight-sided
C3D10 elements, conservative dead nodal/surface-resultant forces and unchanged
homogeneous displacement constraints. Nonzero preload is required; unloaded
analysis remains the existing modal workflow. Principal Green strain cannot
exceed 1%. Plasticity, thermal preload, contact, follower pressure, centrifugal
loads, nonzero prescribed displacement and free-free qualification are excluded.
The 1% strain bound is a declared material/kinematic envelope, not a strength limit.

Each fresh request runs:

1. A separate `*STEP, NLGEOM` / `*STATIC` calculation using the existing nonlinear service.
   Every accepted increment must pass finite-deformation force/moment equilibrium
   and stress-integrated reaction checks. The final state must pass an additional
   elastic constitutive and strain-envelope check.
2. The identical static history followed immediately by `*STEP, PERTURBATION`
   and `*FREQUENCY`. No intervening analysis or new perturbation loads are allowed.
3. The identical static history followed by `*STEP, PERTURBATION` and
   `*FREQUENCY, SOLVER=MATRIXSTORAGE`. The matrix-only procedure has no mode-count
   data line. It exports `.sti`, `.mas` and the exact free-DOF `.dof` map.

Existing checked preloads skip the first solve and are copied after replay.
The request records their exact manifest SHA-256; missing, changed, failed or
plastic preloads are refused. The preload and both perturbation stages must use
the same executable hash. This is a checked repeat of the load history, not a
solver restart or an unverified initial-stress injection.

Both repeated histories independently pass nonlinear replay. Their final nodal
displacements, reactions and four-point Cauchy stresses must reproduce the source
within `2e-5` of a global field scale, with small dimensional floors for near-zero
loads. All native/static/matrix decks, requests, manifests and file inventories
are bound. Missing/unlisted/linked files and exports inside the archive are refused.
Cancelled or failed runs retain diagnostics and cannot open as checked results.

For portable replay, recomputed dead-force rows allow at most `2e-12` times the
total absolute nodal-force scale per component. This accommodates BLAS-dependent
surface-quadrature roundoff; duplicate/nonfinite load rows and meaningful force
changes are refused. Every deck section outside those rows remains byte-exact,
and the archived native bytes retain their original checksums.

## Independent physics checks

For CalculiX `*ELASTIC` with NLGEOM, ANVIL evaluates the documented linear
relation between second Piola stress and Green strain:

`F = I + grad(u)`, `E_G = (F^T F - I)/2`,
`S = lambda tr(E_G) I + 2 mu E_G`, `sigma = F S F^T / det(F)`.

The resulting Cauchy stress is checked against the native integration-point
stress (`2e-4` relative limit). Physical `det(F)` must remain positive. The
maximum absolute principal Green strain is at most 0.01.

For each returned mode direction, ANVIL differentiates integrated internal force
using `dP = dF S + F dS` and compares its action and energy with the native
tangent matrix. This checks both material and stress stiffness. The modal energy
relative limit is `2e-4`; the matrix-norm-scaled action limit is `2e-6`.
The implementation evaluates integrals and checks matrices; native CalculiX still
performs every production FE solve and eigenanalysis.

A full Cholesky factorization of the diagonally scaled native free-DOF tangent
must succeed, with minimum squared diagonal pivot above `1e-10`. This catches
unstable states even if the requested frequency range returns positive modes.
To bound memory and work, 029 accepts at most **3,000 free DOFs**. The dense
matrix itself occupies at most 72 MB. This numerical positive-definiteness check
is not a nonlinear buckling load or collapse prediction.

Existing eigenpair backward-error, Rayleigh quotient, frequency identity,
fixed-DOF and mass-orthogonality checks also apply. Native DAT and FRD mode
shapes and every static FRD frame must agree. Translational participation and
effective mass retain the [028 free-DOF convention](ANVIL_028_MODAL_STUDIES.md).
Physical mass is based on reference volume and density; it is not replaced with
the constrained reference mass or deformed volume times reference density.

## Desktop, CLI and exports

The File menu exposes **Run prestressed modal request**, **Run modes from checked
elastic preload**, and **Review checked prestressed modal run**. The second route
uses the Analysis panel's density, mode-count and timeout fields; the selected
preload supplies the exact geometry, material, constraints and loads.

The review shows frequencies, directional effective mass, preload checks, repeated
state differences and tangent checks. It opens the checked nonlinear preload,
modal mass table or animated mode viewer. At zero display amplitude the viewer
shows `X + u_preload`; animation adds only the chosen normalized mode times its
display amplitude. Changing amplitude never changes preload, frequencies or mass.

CSV retains modal/participation tables and adds `preload_nodes.csv` and
`preload_checks.json` with the source hash. VTU coordinates represent the physical
preloaded configuration, with separate `reference_position_m`,
`preload_displacement_m`, unit-peak vectors and mass-normalized vectors. Display
amplitude is excluded from exported physical geometry.

```powershell
# Fresh static preload plus checked prestressed modes:
python -m anvil run-prestressed-modal examples/prestressed-modal.json --output runs

# Bind settings to a previously checked elastic nonlinear run:
python -m anvil prestressed-modal-request <preload-folder> --density 2700 --modes 6 --output prestressed.json
python -m anvil run-prestressed-modal prestressed.json --preload <preload-folder> --output runs

python -m anvil inspect-prestressed-run <run-folder>
python -m anvil export-eigen-csv <run-folder> --output exports
python -m anvil export-eigen-vtu <run-folder> --mode 2 --output exports/mode-2.vtu
python -m anvil.prestressed_ui <run-folder>
```

Use `--executable` or `ANVIL_CALCULIX_EXECUTABLE` to select CalculiX 2.23.
The headless workflow requires `.[modal]`; desktop review requires `.[workbench3d]`.
No new dependency is added. `export-prestressed-input` writes the three decks and
reports `export_only`; it does not claim equilibrium or native execution.

## Native qualification

`acceptance-prestressed-modal --require-native` uses a 0.5 × 0.03 × 0.02 m
cantilever, E = 70 GPa, nu = 0.3, density = 2700 kg/m³. Separate coarse/fine
meshes carry ±4,000 N axial end resultants. The reference solves the independent
Euler–Bernoulli characteristic for `EI w'''' - N w'' = rho A omega² w`, with
clamped root and `w'' = 0`, `EI w''' - N w' = 0` at the free end. The beam
limit is compared with the first bending pair; it is not treated as an exact
3D elasticity solution.

Additional cases cover an unloaded modal run, a 0.04 N near-zero preload, reuse
of the fine tensile preload with fourfold density, and rejection of an unstable
compression at 120% of the analytical first cantilever buckling load. There are
six successful prestressed workflows (one reuses its preload), one unloaded
workflow and one intentionally rejected unstable workflow.

The 2026-11-01 Linux CalculiX 2.23 run passed all benchmark criteria:

| Check | Observed | Limit |
| --- | ---: | ---: |
| First-pair beam reference difference | 0.4194% | 3% |
| Last mesh frequency change | 0.6867% | 2% |
| Near-zero versus unloaded frequency difference | 1.3631e-6 relative | 2e-5 |
| Fourfold-density frequency scaling error | 1.624e-7 relative | 2e-5 |
| Fourfold-density effective-mass scaling error | 1.019e-8 of physical mass | 2e-5 |
| Tension stiffens / compression softens | Both pass | Required |
| Unstable tangent refused | Pass | Required |

A separate native fixture combines axial and transverse dead loads, so replay
and viewer tests also exercise physical bending deformation. See
[fixture provenance](../tests/fixtures/prestressed_native/README.md).

Full regression: **1,000 passed, 122 skipped**; focused regression:
**114 passed, 4 skipped**. Four Qt review/control-routing
checks passed on the offscreen platform, including physical preload geometry,
mode/amplitude controls, archive reopening, exports and child-window ownership.
The review screenshot was inspected. Live Qt/OpenGL rendering is not available
in this runner and remains part of Windows acceptance; the Windows desktop test
also captures the mode view. Existing native modal/buckling regression: **5 passed**.
The recorded preload and prestressed archive replayed with Haswell, Sandybridge,
Prescott and Nehalem BLAS kernels. Compilation, focused static checks and both
PowerShell script syntax checks passed. Windows acceptance remains a separate
user gate.

## Windows validation

From the exact PR checkout at `structures/anvil`:

```powershell
& .\scripts\Test-PrestressedModal.ps1 -DesktopChecks -NativeChecks -Launch `
    -CalculiX 'C:\Users\YourName\AppData\Local\Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe'
```

The script creates a fresh Python 3.12 environment and records focused/full
tests, desktop routing, compilation, native qualification and an evidence
summary. Launch opens the fine tensile result. Without native checks it opens the
recorded elastic fixture. No Actions workflows are changed or dispatched.

Manual acceptance: inspect source and tangent checks; open the preload and modal
mass dialogs; animate modes and vary amplitude without changing physical values;
export CSV/VTU outside the run; close/reopen and repeat child review. John merges.

## References and next work

Primary solver reference: [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf),
sections 6.8.1 (elastic law), 6.9.2 (frequency analysis), 7.63 (`*FREQUENCY`) and
7.125 (`*STEP`). The beam characteristic is derived from the stated differential
equation and boundary conditions and tested against the unloaded 1.875104 root.

Next: broader assembly/connection authoring and nonzero prescribed displacement,
then separately qualified contact. Transient thermal and forced dynamics remain
separate milestones. Prestressed mesh tracking, thermal prestress and plastic
perturbation semantics require additional physical qualification.
