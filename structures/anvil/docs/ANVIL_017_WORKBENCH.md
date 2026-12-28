# ANVIL 017 — embedded 3D workbench and coupling foundation

Version 0.17.0 builds on PR #157, including its Windows short native-workspace
fix. Merge #157 first. This PR adds an actual embedded 3D desktop and an
experimental preCICE protocol foundation. It does not add a production CFD/FE
participant or claim that an ANVIL/Whisper FSI simulation is qualified.

## 3D desktop

The main application's **3D solids** button now launches the Qt workbench in
its own process. `python -m anvil solid-gui` and `anvil-3d` launch it directly.
The existing Tk engineering and membrane workspaces retain their services.

- Embedded PyVista/VTK viewport with immediate box/cylinder preview; STEP volume
  meshing uses the existing isolated Gmsh service.
- Model tree with named CAD faces, supported-node counts, loads and result state.
  Left-click an exterior surface to identify its real zero-based solid element,
  one-based CalculiX face number and named CAD region. Picking preserves the
  quadratic-face subdivision's original identifiers, including deformed views.
- Selected-face highlighting; fixed XYZ supports; consistent total surface
  vector forces or inward pressure; material editing; visible support markers
  and normalized force-direction arrows. Arrow lengths are visual indicators,
  not force-magnitude scaling. Existing saved models retain their nodal forces
  and partial constraints; this UI adds full XYZ face supports.
- Background native meshing, solving and study jobs use shared ANVIL services.
  Workers capture only copied model inputs and queues; all Qt/VTK updates remain
  on the main Qt thread. File actions are disabled while a job runs. Closing
  waits for the bounded job to finish rather than destroying its active UI.
- Checked native result review: displacement magnitude/XYZ, six global nodal
  stress components, three principal stresses, nodal von Mises and each element's
  unaveraged Gauss-point peak von Mises. Nodal stresses are explicitly labeled
  extrapolated/averaged. Deformation scale, draggable X/Y/Z clipping and sections,
  edges, support/load overlays, fit/isometric and axis views are in the window.
- Closest original input-node probe with coordinates/displacement/stress; model
  open/save, native input export, checked-run reopen, CSV/VTU export and viewport
  screenshot. Immutable native result archives are preserved.
- Changing geometry settings requires regenerating the volume mesh before
  solving. Material edits discard the displayed result; supports/loads also
  invalidate it. Solver consistency checks and the 016 numerical limits apply.

The renderer is optional. `import anvil` still imports no Qt, Tk, Gmsh,
PyCCX, PyVista/VTK, Matplotlib, SciPy or preCICE and starts no runtime probes.

## Windows test commands

Run after the #157 workspace-fix checks pass. This branch already contains that
fix; the dependency PR should be merged before merging this one.

```powershell
cd C:\src\Anvil
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-017-3d-workbench-coupling
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-017-3d-workbench-coupling
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil

& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh,thermal,workbench3d]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
& .\scripts\Install-CalculiX.ps1
if ($LASTEXITCODE -ne 0) { throw "CalculiX setup failed." }

$env:ANVIL_GMSH_TEST = "1"
$env:ANVIL_VIEWER_TEST = "1"
$env:ANVIL_QT_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest -ra
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m anvil solid-gui
```

The `workbench3d` extra pins PySide6-Essentials 6.10.2, PyVistaQt 0.13.1,
QtPy 2.4.3, PyVista 0.49.1, VTK 9.7.1, PyCCX 0.2.0 and Gmsh 4.15.2.
Essentials supplies the Qt Core/Gui/Widgets used here without requiring Qt's
complete Addons bundle. The native CalculiX executable is still separate.

Desktop acceptance: generate the default box, click `xmin` or choose it from
**Selected face**, **Fix selected face (XYZ)**, choose `xmax`, add the default
-100 N Z force, and solve. Rotate the result, change fields, scale deformation,
clip/section, probe a node, export CSV/VTU, then reopen the saved native run.
STEP imports require one watertight solid and reviewing its named face choices.
The separate membrane/engineering interfaces remain available through the normal
`python -m anvil` launcher. Neither removed JSON nor Integrations tabs return.

## preCICE foundation — experimental

Core **3.4.0** and Python bindings **3.4.0** are the selected protocol API. They
run in a separately selected Python environment, keeping native MPI/library
requirements out of the normal Windows 3D installation. Neither package is
installed by `workbench3d`.

Implemented:

- Versioned SI `CouplingReference`, original configuration generation and an
  explicit single-process participant lifecycle using the real preCICE API.
- Serial implicit two-participant exchange of vector forces and displacements,
  conservative force mapping and consistent displacement mapping over three
  matching 3D interface points. The compliance participant reverses node order,
  so checks bind by coordinate rather than assuming matching integer IDs.
- Initial data, time windows, checkpoint save/restore and rollback; accepted
  history contains completed windows only. Runtime/core/build/binding and
  participant-source identity are recorded.
- Two-process supervision with no shell, bounded logs/time/output, peer shutdown
  after any failure, preservation of diagnostics, and solver-free native-record
  checksummed review with reproduced reference math.
- Desktop readiness/protocol controls under **Coupling foundation**, plus CLI:

```powershell
# Select an existing compatible Python environment; do not use a directory here.
$env:ANVIL_PRECICE_PYTHON = "C:\path\to\qualified-runtime\python.exe"
& .\.venv\Scripts\python.exe -m anvil check-coupling-runtime --output .\runs
& .\.venv\Scripts\python.exe -m anvil export-coupling-reference --output .\runs
& .\.venv\Scripts\python.exe -m anvil acceptance-coupling --output .\runs
# A passing run can be reopened without loading the native binding:
# python -m anvil inspect-coupling-run <reference-run-folder>
```

Those commands require an already configured runtime. The placeholder path is
not an installed Windows runtime. Consult the official
[preCICE installation](https://precice.org/installation-packages.html) and
[Python bindings](https://precice.org/installation-bindings-python.html) guidance
for native Windows/MSYS2 or a separate Linux environment. Native Windows preCICE
bindings are not supplied by this PR. For Linux, the development runtime used
conda-forge `python=3.12`, `precice=3.4.0`, `pyprecice=3.4.0` in an isolated prefix.
Select that prefix's actual Python executable using `--python` or the environment
variable above. `ANVIL_PRECICE_LIBRARY_PATH` optionally prepends that runtime's
library directory to child-process library search paths.

Runtime checks distinguish a loaded library from working transport. This
container loaded real core/bindings 3.4.0 and passed the native
`precice-config-validate` configuration check, but denies network-interface
enumeration required by socket communication. The paired native benchmark is
therefore **not accepted on this host**. The opt-in native test reports a skip
with that precise reason; CLI acceptance returns a failure and retains a report.
Do not interpret protocol unit tests or configuration validation as native
coupling acceptance. MPI's UCX transport was restricted to `self` for this
container's single-process import probe; that is not a general MPI setup recipe.

A conda-forge binding package observed during development reports `0.0.0` in
Python distribution metadata despite an installed `pyprecice=3.4.0` package.
The probe handles that exact case by reading and recording its conda package
name/version/build/hash, retaining both the metadata and effective version.
It does not accept an unexplained `0.0.0` package.

## Reference math and remaining qualification

The algebraic loading reference computes
`F = k_loading (u_free - u)` and the compliance reference computes
`u = F / k_structure`, independently at each interface point. Thus
`u = k_loading u_free / (k_structure + k_loading)` and
`F = k_structure u`. These are protocol acceptance references, not an in-house
FE or CFD solver. The checker verifies field values, action/reaction resultants
and moments, constitutive/compliance equations, matching accepted times and
implicit rollback/finalization evidence. Defaults use three accepted windows,
a fixed `2e-7` check tolerance and a contractive stiffness ratio <= 0.8.

Linux qualification completed for real embedded Qt/VTK interaction, cell picking,
face assignment, native Gmsh/CalculiX solve and review, field changes, clipping,
sections and screenshots. Checkpoint/rollback and supervisor unit tests pass;
real preCICE core/binding loading and native configuration validation pass.
Full two-process preCICE acceptance on an unrestricted host and Windows desktop
acceptance remain outstanding. Production ANVIL/Whisper FSI, adapter-specific
CalculiX/SU2 compatibility, dynamic coupling and nonmatching-surface qualification
are subsequent work. In particular, standalone CalculiX 2.23 does not by itself
qualify preCICE's separately versioned CalculiX participant adapter.

The spreadsheet inventory now distinguishes **experimental** preCICE foundation
code from implemented solver/UI capabilities; it does not promote deferred CFD
participants. PyVistaQt and Qt for Python are direct UI additions outside the
original spreadsheet. See the updated notices and build pathway.

Final expanded Linux suite: **538 passed, 23 skipped**. The skips are 22
unavailable MYSTRAN/Elmer native tests and the explicitly transport-blocked
preCICE pair. Actual CalculiX, native Gmsh, Tk and embedded Qt/VTK checks were
enabled. The 3D desktop test exercises real picking, material/support/load setup,
background native solve, checked review, field changes, clipping/sections and
rendered screenshots in an isolated Qt process.


## Windows deep-archive meshing fix

The first Windows 017 suite reported **557 passed, 3 skipped, 1 failed**.
The embedded Qt/VTK acceptance passed. The failure occurred in Gmsh process
creation with WinError 267 before the native solve: the deliberately deep
acceptance archive was still being passed as the mesher's working directory.

Both Gmsh and CalculiX now use the same bounded workspace service on Windows.
Gmsh runs under a private job in `%TEMP%\anvil-gmsh` (optionally overridden by
`ANVIL_GMSH_WORK_ROOT`); its request and STEP input are staged there. Logs, mesh,
and source inputs are preserved in the requested archive on success or failure.
Only the job's own temporary directory is removed, and copy failures retain it.
No physical check tolerances changed. The mesher's subprocess working directory
and its input/output directory argument both use the short path.

Regression coverage simulates Windows launch rejection for paths of 260 or more
characters and checks primitive/STEP inputs, archived hashes, failure logs and
cleanup. Real Gmsh and CalculiX acceptance also force the short-path policy on
Linux. The Windows rerun remains the final check for the reported platform.

From the updated 017 branch in `structures\anvil`:

```powershell
git pull --ff-only origin agent/anvil-017-3d-workbench-coupling
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

& .\scripts\Install-CalculiX.ps1
if ($LASTEXITCODE -ne 0) { throw "CalculiX setup failed." }

$env:ANVIL_GMSH_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest .\tests\test_solid_meshing_workspace.py .\tests\test_calculix_workspace.py .\tests\test_solids_meshing.py .\tests\test_solids_native_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native workspace acceptance failed; retain diagnostics." }

$env:ANVIL_VIEWER_TEST = "1"
$env:ANVIL_QT_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest -ra
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain diagnostics." }
```

## Detailed STEP imports and cancellation

The Windows user confirmed primitive preview, meshing, picking, assignment,
solving and contours, but a complex STEP import did not complete successfully.
That specific CAD file has not been supplied; its failure is not diagnosed.
The import contract remains one watertight connected solid (not an assembly),
up to 64 MiB of source data, 30,000 nodes and 12,000 quadratic tetrahedra.

The workbench now shows elapsed meshing time and its 120-second native limit,
with a **Cancel mesh** button that remains enabled while inputs are locked.
Closing during a mesh job requests cancellation and waits for native process
cleanup before closing the window. Cancellation kills and joins the worker
process; bounded logs and inputs are archived and the previous model is retained.
A failed import does not replace the current mesh or results.

Meshing checks node/element budgets after the linear mesh, before quadratic
conversion and ANVIL postprocessing, and again after conversion. Failure messages
show body counts, budget excess or CAD/mesh validation errors in the UI rather
than just the subprocess exit code. `mesh-progress.json`, `mesh-error.json`
(on worker error), stdout/stderr and `run.json` remain in the mesh archive.
Early budget rejection does not avoid the cost of importing CAD or generating
its first linear mesh; timeout and cancellation cover those stages.

For a detailed model, use the correct source units and begin with a coarser mesh.
Assemblies need a single solid exported from CAD, and small details may need
simplification. These controls do not add CAD healing, assembly analysis or
qualification of arbitrary STEP geometry.

To collect the most recent mesh attempt after reproducing a STEP failure:

```powershell
$latest = Get-ChildItem .\runs -Directory -Filter "solid-mesh-*" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($null -eq $latest) { throw "No mesh diagnostics found in this runs folder." }
Get-Content -Raw (Join-Path $latest.FullName "run.json")
Get-Content (Join-Path $latest.FullName "mesh.stderr.log") -Tail 60 -ErrorAction SilentlyContinue
```
