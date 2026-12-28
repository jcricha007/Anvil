# ANVIL 015 — preCICE prerequisite batch

Version 0.15.0 completes the agreed bounded linear prerequisite workflows in one
reviewable batch. It stops **before preCICE**. New native adapters are experimental
until the native acceptance command passes on the user's runtimes. Passing
source-format fixture tests is not native solver acceptance.

## Delivered workflows

| Workflow | Implementation | Validation / boundary |
| --- | --- | --- |
| Beam section recovery | Native CBAR engineering forces, bending-plus-axial normal stress at four PBAR corners, local axes, signed end moments, CSV and saved review | Traditional cantilever force/energy formulas; checks axial stress is added exactly once |
| General planar frames | Arbitrary connected XY member networks, rectangular sections, nodal forces/moments, zero supports, optional shear flexibility and nodal temperature loads; native MYSTRAN SOL 1 | Global/internal equilibrium, integrated axial strain/curvature/shear, corner stress and work/energy; test-only independent 6×6 frame assembly |
| Flat bending shells | Counterclockwise XY CTRIA3 mesh, PSHELL membrane/bending/shear properties, nodal force/moment loading, physical DOFs 1–5, drilling rotation suppressed | Native local face fields rotated to global XY, plane stress constitutive relation, membrane/MIN3 rotation-gradient fiber kinematics with propagated print rounding, native element nodal-force assembly and equilibrium; Navier bending benchmark in native batch |
| Steady conduction | Explicit Elmer mesh/SIF, scalar Kelvin BCs on named boundaries or nodes, constant conductivity and volumetric heat source | Native ASCII VTU bound to exported coordinates/connectivity; Fourier flux recovery, free-node heat residual, prescribed temperatures, heat balance and maximum principle for zero source |
| Thermal expansion | Sequential Elmer heat and 2D plane-stress elasticity, isotropic expansion, reference Kelvin temperature, displacement supports | Original CST recovery/residual checks, exact free/restrained uniform-temperature benchmarks; stresses/reactions are recovered from native displacement/temperature, not claimed as independently parsed native stress fields |
| One-way pressure transfer | SI face pressures, explicit proper 3D rotation/translation, centroid projection and barycentric target loading, offset couples | Total force and moment checks; rigid virtual-work regression; reject unmapped centroids/excess offsets; no nearest-neighbor force dropping |
| One-way temperature transfer | Verified Elmer archive → frame node temperatures using linear triangle interpolation | Explicit Kelvin, expansion coefficient/reference temperature; reject points outside thermal domain; subsequent MYSTRAN thermal-load solve |
| Shared review | Headless API/CLI and separate **Engineering** desktop workspace, model presets/open/save, native input export, asynchronous solves, field view, portable copies, node/element CSV | Reopen checksums and recompute results/checks from archived native F06/VTU without locating a solver |

The existing three main input tabs stay Plate builder, Mesh project and Mesh
study. There is no Integrations or Case JSON tab. The Engineering workspace's
Native fields view is a read-only numerical result inspection panel.

## Scope and numerical limits

- SI metres, newtons, pascals, joules, watts and Kelvin; zero-based application IDs.
- Linear static isotropic materials, small deformation (maximum displacement
  5% of model span), one material per model, flat shells only. Frames suppress
  out-of-plane translation/rotations; shells suppress drilling Rz.
- At most 200 frame members, 10,000 engineering nodes and 20,000 triangles.
  Each disconnected component must have adequate supports/temperature BCs.
- No curved shells, 3D solids, beam torsion stress, plasticity, contact, buckling,
  dynamics, transient heat or two-way FSI. Those are later capabilities, not
  represented by the new records.
- Shell membrane/bending energy is informational; transverse shear energy is not
  certified from the available paired face tables. Frame thermal work/energy is
  normalized by the larger of elastic/work energy and the fully restrained
  eigenstrain energy scale, keeping stress-free expansion well-conditioned at
  zero elastic energy. Navier acceptance compares a
  thin square sine-loaded shell with the Kirchhoff reference within 5%; it is a
  benchmark, not a general error bound or stress-convergence certificate.
- Pressure is constant per source triangle, positive compression along minus its
  oriented normal. Each face becomes its exact resultant at its centroid. The
  transfer conserves discrete resultants and rigid work; it is not a geometric
  overlap integration or a full pressure-distribution error estimate. Target is
  the XY plane at Z=0; source vertices must satisfy the explicit offset limit.
  Search budget is 2 million source/target face pairs; partition larger interfaces.
- Temperature interpolation reproduces affine fields, but does not claim heat
  conservation across unrelated meshes. It transfers a temperature state, not heat flux.
- Native output limits/timeouts and diagnostic retention remain enabled. Checksums
  establish file integrity, not authorship or a guarantee of engineering suitability.

## Windows checkout, install, acceptance and launch

The branch must be checked out before installing or looking for new test files.
Run from a clean working tree; retain any local edits before switching branches.

```powershell
cd C:\src\Anvil
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-015-precice-prerequisites
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-015-precice-prerequisites
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh,thermal]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
& .\.venv\Scripts\python.exe -m pytest -ra
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
# Install Elmer 26.2 separately, then select the actual ElmerSolver.exe path.
$env:ANVIL_ELMER_EXECUTABLE = (Read-Host "Full path to ElmerSolver.exe from Elmer 26.2").Trim('"')
if (-not (Test-Path $env:ANVIL_ELMER_EXECUTABLE -PathType Leaf)) { throw "ElmerSolver.exe not found." }
& .\.venv\Scripts\python.exe -m anvil acceptance --require-native --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Batch native acceptance failed; retain the acceptance folder and all diagnostic runs." }
& .\.venv\Scripts\python.exe -m anvil
```

Official Elmer source/releases: https://github.com/ElmerCSC/elmerfem/releases/tag/release-26.2 .
ANVIL does not fetch/install native solver executables automatically. Follow the
upstream installation instructions for your platform. A version mismatch fails
before solving. Blank desktop executable paths use the corresponding environment
variable. The `thermal` extra installs SciPy for node-order binding; it does not
install Elmer. A fresh checkout may create its venv with `py -3.12 -m venv .venv`.

Without native runtimes, `python -m anvil acceptance` writes an **incomplete**
report with `full_native_acceptance: false`. Its exit code describes available
checks only. Use `--require-native` for the merge acceptance gate; missing native
runtimes then produce a nonzero exit. A missing runtime is never reported as a
passing native benchmark.

## Desktop smoke acceptance

1. **Beam benchmark:** enable section recovery, run a native benchmark, inspect
   Section results; export section CSV; reopen its saved folder without solving.
2. **Engineering:** build Portal frame, run MYSTRAN; review field/numerical values,
   export CSV, copy run, reopen copy. Build Flat shell and repeat.
3. Build Conduction or Thermal expansion, select ElmerSolver, run; inspect Kelvin
   contour and raw recovered fields. Set equal endpoint temperatures for the free
   expansion case. Save/open the model and reopen the native run.
4. Open the included shell and pressure examples; Transfer pressure, save the
   resulting model, solve MYSTRAN. Inspect the transfer audit before solving.
5. Open a frame whose nodes lie inside the thermal mesh, Transfer temperature
   from a verified thermal run, save and solve with MYSTRAN.
6. Confirm the main membrane case/results still open/export normally and that a
   failed native analysis retains diagnostics and leaves the desktop responsive.

## CLI examples

```text
python -m anvil engineering-demo frame portal.json
python -m anvil solve-structure portal.json --output runs
python -m anvil solve-thermal examples/thermal-plate.json --output runs
python -m anvil export-thermal examples/thermal-expansion.json --output runs
python -m anvil transfer-pressure examples/pressure-surface.json examples/shell-plate.json --output runs/pressure-transfer-001
python -m anvil transfer-temperature <verified-thermal-run> examples/thermal-frame.json --output runs/temperature-transfer-001
python -m anvil inspect-engineering-run <run-folder>
python -m anvil copy-engineering-run <run-folder> --output portable
python -m anvil export-engineering-csv <run-folder> --output tables
python -m anvil check-mystran-beam examples/beam-cantilever.json --elements --output runs
python -m anvil export-beam-elements-csv <beam-check-folder> --output sections.csv
```

`schema structure`, `schema thermal` and `schema pressure` expose the new version
1.0 contracts. Export-only commands do not claim the native solver has run.
Transfer audits retain the source surface or verified thermal field, the target
before transfer, input/result hashes and the reproduced mapping. The desktop
saves a `<model>.transfer.json` sidecar and carries it into the native archive.
On CLI, pass `--transfer-audit <transfer-folder>/transfer-audit.json` to
`solve-structure` to retain/recheck it with the structural run. A stale audit is
rejected before native execution. `transfer-* --output` must name a new folder,
preserving existing transfer audits.
The output contains `structure.json` ready for `solve-structure`.

## Source provenance

MYSTRAN runtime 19.0.0, source revision
`3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f`: BAR1, WRITE_BAR,
WRITE_ELEM_ENGR_FORCE, OFP3_ELFE_1D, ONE_D_STRESS_OUTPUTS,
WRITE_ELEM_NODE_FORCE, BBMIN3 and BSMIN3 inform the native format/sign checks.
Source: https://github.com/MystranSolver/MYSTRANSolver/tree/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f .

ElmerSolver 26.2, source revision `ab1ecf1b846f5f4e577434e6195153e3581304ed`:
ElmerSolver.F90 version handling, StressSolve.F90 thermal strain/plane stress,
SOLVER.KEYWORDS and upstream ResultOutput cases inform the original adapter.
Source: https://github.com/ElmerCSC/elmerfem/tree/ab1ecf1b846f5f4e577434e6195153e3581304ed .
No upstream native solver source or binaries are copied into ANVIL.

## Next boundary

After native acceptance, select compatible preCICE core/bindings and actual
participants; establish participant ownership, rollback/time-window semantics,
convergence and a coupled reference benchmark. The existing CalculiX adapter
cannot be presumed to adapt MYSTRAN. SU2/OpenFOAM adapters are conditional choices.
The one-way transfer APIs can already be called by a larger Oxcart host without
starting Tk. Standalone use remains supported.

## Batch build verification

On Linux / Python 3.12: **479 passed, 24 skipped** with a real Tk virtual display;
all 24 desktop workflow tests passed. The skipped checks require native runtimes
or explicit Gmsh native opt-in. The standalone 0.15.0 wheel built successfully;
core imports remain headless without importing Tk, Matplotlib, SolidsPy or SciPy.
An isolated pyNastran bulk-data reader accepted the new frame, shell and thermal
frame decks and verified section/material/temperature card fields. pyNastran is
not an application dependency and this does not execute MYSTRAN.

Traditional frame stiffness, conduction/free expansion, shell field/rotation
recovery, force/moment/rigid-work transfer and checksum/native-field tampering
regressions pass using explicitly labeled source-format fixtures. Actual new
MYSTRAN/Elmer native acceptance remains pending and must be completed with the
command above before promoting the new physics from experimental status.

### Windows transfer-audit correction

Temperature transfer audits reproduce either LF or Windows CRLF result JSON bytes
when checking the original source file hash. They retain that recorded hash;
archive byte checksums and independent thermal/structural recovery still apply.
Regression coverage exercises both encodings through transfer, structural solve,
portable copy and solver-free reopen, and rejects wrong hashes and altered fields
even when the altered fields are rehashed.

User-reported Windows native acceptance on 2026-10-20 UTC passed the two beam
benchmarks, general portal frame, pressure-to-native-shell transfer and Navier
shell bending, plus pressure force/moment conservation. Elmer native tests did
not start because the selected executable path named a directory. Elmer
conduction/expansion and sequential native temperature transfer remain pending
a valid installed ElmerSolver 26.2 executable. Directory selections now fail
preflight with a specific instruction to select the executable file.

## Recorded Windows acceptance

Before 016 development, the user confirmed the complete 015 native batch passed
all ten checks on MYSTRAN 19.0.0 and ElmerSolver 26.2-devel revision 11c118114.
Report: `acceptance-20261020T044019-e6921047`, `full_native_acceptance=true`.
This includes temperature transfer from the verified Elmer run to a MYSTRAN
frame. The earlier pending statements above describe the pre-acceptance state.
The official Elmer source tag is `release-26.2`.
