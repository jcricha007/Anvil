# ANVIL 030 — prescribed-displacement projects

Version 0.30.0 adds linear elastic displacement control to single C3D10 solids
and existing conforming bonded assemblies. A project contains its exact mesh,
body materials, explicit shared-node bonds, named node/exterior-face selections,
and independent load cases. The existing static, nonlinear, thermal and modal
request schemas keep their original boundary semantics.

## Inspect a saved request before solving

Run `anvil describe-structural-request examples/structural-project.json` to
validate a request and report its mesh and normalized request identities,
body names, load cases, and independent solve count. This does not execute a
solver, edit the request, or assess results. For existing evidence, use
`anvil inspect-structural-project <run-directory>` instead. To check that a
retained run matches a particular saved request, pass
`--expected-request-sha256 <request_sha256>` using the identity reported above.
The archive is still replayed before its request identity is compared. Use
`--summary-only` to keep the status, counts and identities but omit detailed
result rows. The compact output does not skip any archive checks.

To check the recorded stopping status of a retained run, including failed or
cancelled runs, use `anvil inspect-structural-run-record <run-directory>`.
Copy its `record_sha256` into `--expected-record-sha256` on a later read to
require the same exact `run.json` bytes. Formatting or line-ending changes also
change this digest. A match does not authenticate the archive, check its declared
artifacts, or replay a solver.
It validates only the bounded `run.json` metadata. Declared counts do not
confirm the listed files exist; no artifact checks or replay are performed.

To compare two retained manifests on screen, run
`anvil compare-structural-run-records LEFT RIGHT --brief`. The brief counts
manifest declarations only; omit `--brief` for the detailed JSON, including
member names. Neither output opens those members or replays a solver.

## Workbench workflow

Use **File → Edit / solve structural project** and open
[`examples/structural-project.json`](../examples/structural-project.json).
Alternatively choose **New structural project from active solid**, or open an
existing solid/bonded-assembly request through the editor. An unloaded supported
solid may be saved and edited; solving requires nonzero excitation in every case.

- Give a selection an identifier and a comma-separated list of zero-based node
  IDs or `element:face` pairs (element zero-based, local face 1–4). Existing mesh
  face regions can be aliased directly. Selections belong to the exact mesh hash;
  topology edits require rebuilding them. There is no automatic remesh transfer.
- Assign a translation in metres to each constrained global axis. **Blank means
  free; zero means fixed.** The same node/DOF cannot appear in two boundaries.
  Different DOFs at the same node may be assigned separately.
- Apply a total force or inward pressure per load row. Face resultants use
  consistent quadratic face integration. A node-selection resultant is divided
  equally among its nodes. Forces may act at constrained DOFs; reported reactions
  subtract those applied loads.
- Edit each body's elastic modulus, Poisson ratio and material name. Element
  ownership remains unchanged. Edit explicit bonds only between existing
  conforming bodies; this does not connect separated meshes or create contact.
- Duplicate and rename cases. Increasing positive factors scale **all** forces
  and translations from zero. These are independent linear solves, not a loading
  history, nonlinear continuation, physical time or hysteresis curve.
- Save the portable JSON project or solve all cases in the cancellable worker.
  The active workbench model is unchanged by project review.

The checked review shows reaction/displacement curves per case, boundary and
axis; force and actuator work; physical checks; and spatial displacement,
reaction magnitude or each element's maximum of four unaveraged von Mises IP
values. Display deformation scale changes coordinates only. VTU retains all
four IP stress tensors and von Mises values with reference mesh coordinates.
No averaged nodal stress is substituted for an IP result.

**Review checked structural project** or **Open checked run** reopens a copied
run directory without executing a solver. CSV exports case/boundary comparisons
and checked JSON; VTU exports the selected physical case. Both replay the archive
and refuse changed evidence or destinations inside it. To move an archive, copy
the entire project run directory, including `solves/`.

## Physical and archive checks

[CalculiX 2.23 section 7.4.2](https://www.dhondt.de/ccx_2.23.pdf) requires nonzero
`*BOUNDARY` entries inside the analysis step. Zero support definitions remain in
the model; the static step updates only the prescribed nonzero values.

For a proportional ramp from zero in linear elasticity, the work check is

`strain energy = 0.5 * (applied force · displacement + reaction · prescribed displacement)`.

The independent checker uses native DAT/FRD fields to verify kinematics,
constitutive stress, constrained motion, free equilibrium, stress-integrated
reactions, force/moment balance, native strain energy and external work. Bonded
cases also verify interface action/reaction and each body's equilibrium. Existing
relative check limits remain `2e-4`. A new envelope requires maximum absolute
principal infinitesimal strain ≤ `0.01`; this is a scope limit, not a failure or
geometric-linearity accuracy certificate. Large rotations, contact, plasticity,
finite-strain response and nonlinear displacement control remain unsupported.

Every case is bound to the saved project, selected regions, materials, targets,
factor and generated deck. A comparison requires one native executable SHA-256.
Replay validates complete inventories and hashes, reparses native output and
recomputes checks and summaries. ZIP fixtures preserve native bytes across
Windows line-ending conversion. Only CLOAD face-integration roundoff may differ
when reproducing the deck; prescribed targets and other deck content remain exact.
Integrity hashes establish self-consistency, not authorship/authenticity.

Bounds: 1–8 bodies; at most 7 existing conforming bonds, 200 named selections,
16 cases, 8 increasing factors per case, and 32 solves in one project. Factors
are in `(0, 100]`; negative motion is entered as a signed displacement. Existing
mesh, native timeout/output and aggregate archive budgets also apply. Pressure
requires exterior faces. Existing assembly restrictions on interface/junction
loads and supports remain in force.

## CLI and Windows validation

```powershell
python -m anvil schema structural-project
python -m anvil export-structural-inputs examples/structural-project.json --output runs
python -m anvil run-structural-project examples/structural-project.json --output runs
python -m anvil inspect-structural-project PATH_TO_PROJECT_RUN
python -m anvil export-structural-csv PATH_TO_PROJECT_RUN --output exports
python -m anvil export-structural-vtu PATH_TO_PROJECT_RUN --row 1 --output exports/extension.vtu
python -m anvil.structural_project_ui PATH_TO_PROJECT_RUN
```

`structural-project-from-case INPUT.json --output PROJECT.json` converts an
existing solid/assembly contract. Input export is explicitly export-only.

Run `scripts/Test-StructuralProjects.ps1 -DesktopChecks -NativeChecks -Launch
-CalculiX C:\path\to\ccx_static.exe` from an isolated exact-commit checkout.
The wrapper records source identity, installs Python 3.12 dependencies, runs
focused/full/desktop checks and compilation, executes fresh native benchmarks,
then opens the fresh composite project review. Without `-NativeChecks`, launch
uses the portable fixture and does not claim fresh native qualification.

The fresh native gate uses single-material meshes of increasing density and a
two-material series bar. It checks signed extension/compression reactions,
mixed forces at a moving boundary, force/displacement duality, quadratic energy
scaling, support work, bond force and rejection beyond the strain envelope.
Additional freely contracting bars check nu=0.3 and cyclic permutations through
all three global displacement axes. Analytical references are `k = EA/L` and
`k = A / (L_left/E_left + L_right/E_right)` with zero Poisson ratio.
This axial benchmark does not establish general mesh accuracy.

Local validation also covers malformed/overlapping selections, changed native
and derived fields, changed case/material/target binding, inventory/solver
identity changes, export immutability, real editor controls, plots, background
job routing and cancellation. Qt offscreen tests exercise spatial data and
controls; live Qt/VTK rendering and Windows execution remain John's acceptance
gate. The Windows desktop test retains live screenshot capture.

## Path forward

The [resource decisions and ordered roadmap](OPEN_SOURCE_PATH_2026-11-02.md)
record remaining upstream capabilities and evaluation criteria. The next layers
are Gmsh local refinement/quality, separately qualified frictionless contact,
transient thermal, forced dynamics, then broader material/interchange needs.
PrePoMax is a workflow/comparison reference, with no source or binary imported.
The existing matplotlib extra is also included in `workbench3d` for project plots;
there is no newly introduced third-party library or solver dependency.

John retains merge authority. Keep Actions manual; commits use `[skip ci]`.
