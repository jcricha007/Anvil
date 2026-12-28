# ANVIL 018 — CAD and mesh interoperability

Version 0.18.0. This batch connects imported geometry and existing FE meshes to
ANVIL's standalone 3D workbench and its headless services. It also establishes
exchange records and a schematic schema for a future Oxcart analysis host.

## Delivered capabilities

| Input | Service / desktop behavior | Qualification and limits |
| --- | --- | --- |
| STEP / STP | Inspect solids, select one body, optional sewing, C3D10 meshing | Native Gmsh; existing STEP import remains compatible |
| IGES / IGS | Inspect solid or surface CAD, optionally reconstruct a closed solid, mesh | Real generated solid/surface fixtures, mm and inch units |
| BREP | Import unitless CAD with selected source units; publish normalized SI BREP | Native volume/bounds and exchange roundtrip |
| Abaqus-style INP, including nTop FE exports | Explicit C3D4/C3D10 coordinates, arbitrary IDs, node/element sets and S1..S4 surfaces | Original scoped parser; generated continuation/set fixtures and actual CalculiX solve. A vendor-generated nTop file has not been supplied |
| Gmsh MSH | meshio 3.0 reader, physical surface groups and explicit quadratic ordering | Real Gmsh 2.2/4.1 and nontrivial quadratic topology |
| VTU | Native PyVista/VTK unstructured grid reader | ASCII and compressed/raw VTK output; homogeneous tetra/tetra10 volumes |
| STL / OBJ / PLY / 3MF | Surface preview and explicit volume meshing for suitable closed shells | Real readers, Gmsh reconstruction/Netgen optimization and native cube tension check; no arbitrary-surface certification |
| SLDPRT / SLDASM | Optional read-only SolidWorks-to-STEP export, followed by CAD inspection and single-body selection | **Experimental**. Native part and assembly Windows acceptance required; mock COM tests are not that acceptance |
| NTOP | Prepared notebook export through a selected licensed nTop Automate runtime; route its CAD/FE mesh/surface output into existing services | **Experimental**. JSON/command, source-copy, failure and cancellation contracts tested with stand-ins. Native notebook acceptance required |

Geometry preflight reports body counts, volumes and face counts. CAD inspection
shows body bounding boxes, not an FE mesh. Select a single body and generate its
volume mesh for face picking. Selecting one body from a multi-body file does not
create assembly connections or contact. Generated meshes still require one
connected solid, one isotropic material, at most 30,000 nodes / 12,000 C3D10s.

The optional sewing operation fixes degenerate geometry and sews/makes solids;
small-edge and small-face removal are disabled. Its tolerance is 1e-8 m and its
before/after body/volume evidence is recorded. It is not guaranteed CAD repair.
Changes to the inspected source hash or selection options require inspection
again. Mesh and CAD jobs retain cancellation, time and output limits and short
Windows workspaces.

## Units and interpolation

- STEP's embedded units are converted to the selected target units, then SI.
- IGES's declared units are converted by OCCT to its default millimeters, then
  SI. Gmsh 4.15.2's fresh-process IGES reader rejects explicit target-unit setup;
  the qualified default path avoids that bug. Both mm/inch fixtures yield the
  same expected SI volume. The selected units do not override IGES declarations.
- BREP has no unit declaration; the selected source units are authoritative.
- INP/MSH/VTU and STL/OBJ/PLY require explicit source length units.
- 3MF uses its embedded unit declaration and scene transforms.

Homogeneous linear tetrahedra are promoted to straight C3D10 elements with
shared edge midpoints. This adds interpolation DOFs and is not a promise that
results equal the original linear discretization. Original node-set membership
is preserved, so new mid-edge nodes are not automatically constrained by a
corner-only node set. Use a named face set to constrain the complete quadratic
face, or export a quadratic FE mesh from the authoring tool. Element sets and
original node/element ID maps remain in mesh provenance; INP names are
canonicalized to uppercase because the source format is case insensitive.

INP is **mesh-only** interchange: source materials, loads, steps and contact are
not translated. Ignored simulation keywords are listed in provenance; assign
material properties in Pa, supports and loads in ANVIL. Geometry-changing
keywords, includes, multiple parts/instances or transformed instances are
rejected. Hybrid/modified tetrahedra and other element families are rejected.
Up to 512 sets of each type are supported. Unsupported cells are not silently
converted. Mesh-only imports need independent refinement levels for convergence
studies; the geometry recipe study button cannot silently study an unrelated box.

## nTop and SolidWorks

In nTop, export an FE volume mesh as **Abaqus INP** with named node/element/face
sets, or export CAD as STEP. Surface exports can be inspected as STL/OBJ/PLY/3MF.
Native NTOP files can also use the optional **nTop Automate export** panel.
Prepare a self-contained notebook with an export block whose filename is exposed
as a Text input named `ANVIL export path` (or configure that name in ANVIL).
Choose `export.inp` for FE meshes or `export.step` for CAD, select an installed
licensed nTopCL executable, then select the `.ntop` in Import and exchange.
ANVIL uses a copied notebook and the documented command shape
`ntopcl -j inputs.json -o ntop-results.json source.ntop`; it does not add a save
or trust-bypass flag or collect credentials. With no JSON template, only the
export path is passed and other inputs use notebook defaults. An optional JSON
template can supply other declared inputs; the configured Text input's `value`
is replaced with the private export path. Relative external resources must be
made explicit in inputs; external notebook dependency trees are not packaged.
Failed/cancelled runs preserve logs. This executes a prepared notebook rather
than parsing NTOP/IMPLICIT geometry. A licensed runtime and vendor notebook have
not been available here for qualification.

Sources: [nTop's preparation guide](https://support.ntop.com/hc/en-us/articles/360052833053-Preparing-an-nTop-Notebook-for-nTop-Automate)
and [documented JSON command example](https://support.ntop.com/hc/en-us/articles/360052703693-Running-nTop-Automate-in-Python-scripts).

The optional SolidWorks bridge needs Windows, desktop SolidWorks and pywin32
311. It requests a dedicated COM instance, verifies its PID was not an existing
SolidWorks session, opens the selected part or assembly read-only, clears selections and
exports the complete current configuration through IModelDocExtension.SaveAs3.
It records revision/warnings and checks that the source hash is unchanged.
It does not attach to, close or quit a pre-existing session. Normal completion
quits its owned session; timeout/cancellation cleanup is limited to its recorded
PID/image/creation-time identity. A failure during COM startup before ownership
can be recorded cannot safely identify a process for termination. No broad
SolidWorks process kill is performed. Assemblies use the current resolved
configuration, then the exported bodies are inspected and one body is selected
for meshing. Assembly warnings and split or externally referenced STEP output
are rejected. Component files must remain available to SolidWorks at their
original locations; only the top-level source file is hash-checked, and dependency
trees are not archived. Assembly contact, connections, multiple materials,
suppressed components, Connected/Makers-specific API behavior and alternate
configurations are not qualified. Export one self-contained STEP manually if
the installed variant is unsupported.

For surfaces, **Mesh closed surface as volume** uses the selected import file,
source units and Geometry panel's mesh size in meters. It requires one connected,
outward-oriented watertight shell without duplicate or degenerate triangles;
open shells, cavities represented as disconnected shells and assemblies are
rejected. The volume path caps the source at 20,000 triangles and retains the
30,000-node / 12,000-C3D10 budget. Gmsh reconstructs discrete surfaces and applies
its Netgen optimizer before straight quadratic interpolation. Mesh volume must
agree with the input shell within 2%, and all existing Jacobian/connectivity and
solver checks still apply. This reproduces the **faceted surface**, not original
CAD curvature; topology checks alone do not establish absence of every possible
self-intersection. Inspect the result and perform independent mesh convergence.
A standalone Netgen mesher adapter remains later evaluation work.

## Portable exchanges and the future shared Workbench

The reusable boundaries are:

- `inspect_cad` / `mesh_solid`: CAD inspection, optional healing, selected-body
  meshing. CAD jobs publish `artifact.json` for normalized SI `geometry.brep`.
- Generated meshes also publish `mesh-artifact.json`; imported volume/surface
  jobs publish `artifact.json` for their normalized JSON payload.
- `import_interchange` / `read_interchange`: bounded readers and checksummed
  archives. They preserve the source bytes and normalized payload for reopening
  without the original source location or the authoring application.
- `ExchangeArtifact`: version, producer, payload type, SI units, payload SHA-256
  and parent hashes. `verify` checks the payload; `stale_parents` compares the
  host's current upstream hashes. Artifacts are checksummed, not digitally signed.
- `WorkflowProject`: acyclic typed ports/links for geometry, volume/surface meshes,
  analysis results and scalar/vector fields. It rejects unknown systems,
  incompatible ports, duplicate input producers and cycles. The schema validates
  a schematic; it does not execute Whisper or another application.

The goal is a shared project schematic connecting **Whisper**, **ANVIL**, and a
future vibration/other-analysis participant. Each remains independently usable.
Shared geometry can feed separate CFD and structural meshes: a shared artifact
kind does not make one application's element family usable by another solver.
Field adapters must additionally validate physical quantity, coordinate frame,
units, topology and transfer conservation. Existing audited pressure/temperature
transfer remains the implemented route; the scalar/vector port tags alone do
not certify a physics mapping.

Next architecture milestones are a project host UI and artifact registry,
parameter propagation and update scheduling, analysis-system adapters, and
validated field transfers. Modal/buckling and response analysis can then be
provided by qualified solver adapters. A coupled preCICE operation belongs
inside a system with its own time-window/checkpoint lifecycle rather than as
an unvalidated cycle in the static project DAG. Native paired preCICE
qualification remains pending; this PR does not expand that claim.

Validate the example schematic (does not execute it):

```powershell
& .\.venv\Scripts\python.exe -m anvil validate-workflow .\examples\workflow-schematic.json
```

## Validation before Windows acceptance

- Full suite with native Gmsh 4.15.2, CalculiX 2.23 and offscreen VTK:
  **586 passed, 53 skipped**. This includes CAD normalization/selection, IGES
  sewing and inch units, imported-mesh native solution equivalence, real mesh
  and surface readers, closed-shell meshing and native tension, portable archive
  checks, notebook command/failure/cancellation contracts, and existing solid benchmarks.
- Lightweight environment without the interchange/viewer/solids extras:
  **535 passed, 104 skipped**. Optional reader tests skip when their packages are
  absent; INP and workflow-contract tests still run.
- The 0.18.0 wheel builds and imports without loading Gmsh, Trimesh, PyVista,
  VTK or Qt. Its workflow validator accepts the example schematic.

The current host cannot provide the display/OpenGL widget needed for embedded
Qt acceptance. A forced offscreen Qt run failed at widget initialization;
offscreen VTK rendering passed. Desktop, native SolidWorks/nTop, unavailable
MYSTRAN/Elmer runtimes and paired preCICE qualification remain separate gates.
The Windows sequence below enables the embedded desktop test.

## Windows setup and acceptance

Close ANVIL before updating. From a fresh PowerShell:

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-018-cad-mesh-interchange
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-018-cad-mesh-interchange
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh,thermal,workbench3d,interchange,solidworks]"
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

Desktop checks: choose STEP/IGES/BREP in Geometry, inspect, select a body and
mesh it. In Import and exchange, import `examples\ntop-style-c3d10.inp` in mm;
select BASE and fix its node set, then choose LOAD_FACE in Material/supports,
add a load and solve. Also preview STL/3MF and confirm preview alone cannot
solve. For a simple closed outward-oriented shell, use **Mesh closed surface as
volume**, assign supports/loads, solve and inspect its faceted result. Confirm
an open shell is rejected for volume meshing. Try cancellation and reopen a
saved import directory. The example INP
is synthetic ANVIL-authored interchange data, not a vendor nTop export.

Optional **real SolidWorks** gate with an existing disposable/test part:

```powershell
$env:ANVIL_SW_IMPORT_TEST = "1"
$env:ANVIL_SOLIDWORKS_PART = (Read-Host "Full path to a test SLDPRT").Trim('"')
if (-not (Test-Path $env:ANVIL_SOLIDWORKS_PART -PathType Leaf)) { throw "Part not found." }
& .\.venv\Scripts\python.exe -m pytest .\tests\test_interchange_native.py::test_native_solidworks_read_only_step_bridge -ra
if ($LASTEXITCODE -ne 0) { throw "SolidWorks import acceptance failed; retain diagnostics." }
```

To qualify assembly export separately, set `ANVIL_SOLIDWORKS_ASSEMBLY` to a test
`.sldasm` with all its components available and rerun that same test. The part
and assembly gates skip independently when their path is unset. In the desktop,
import the assembly, inspect its exported bodies and select one body to mesh.
This does not qualify assembly contact, joints or material assignments.

Optional **real nTop Automate** FE export gate: prepare the notebook as described
above, with an Abaqus INP export controlled by the Text input. Then run:

```powershell
$env:ANVIL_NTOP_EXECUTABLE = (Read-Host "Full path to nTopCL executable").Trim('"')
$env:ANVIL_NTOP_NOTEBOOK = (Read-Host "Full path to prepared test NTOP notebook").Trim('"')
$env:ANVIL_NTOP_INPUT_JSON = (Resolve-Path .\examples\ntop-export-inputs.json).Path
$env:ANVIL_NTOP_EXPORT_INPUT = "ANVIL export path"
$env:ANVIL_NTOP_MESH_UNITS = "mm"
$env:ANVIL_NTOP_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest .\tests\test_extended_imports.py::test_native_prepared_ntop_notebook_exports_valid_fe_mesh -ra
if ($LASTEXITCODE -ne 0) { throw "nTop export acceptance failed; retain diagnostics." }
```

Replace the template with the notebook's generated JSON when it requires other
inputs. This gate executes the selected notebook through the licensed runtime.
ANVIL never supplies a license or a trust bypass. Timeout and cancellation bound
the launched process; external programs independently launched by a notebook
are not an isolated sandbox. Use prepared notebooks whose export behavior you
control. Native SolidWorks/nTop checks are optional for ordinary open-format use.

## CLI examples

```powershell
& .\.venv\Scripts\python.exe -m anvil inspect-cad "C:\models\part.iges" --heal --output .\runs
& .\.venv\Scripts\python.exe -m anvil mesh-solid .\examples\solid-step-geometry.json --cad "C:\models\part.step" --body 0 --output .\runs
& .\.venv\Scripts\python.exe -m anvil import-solid-mesh .\examples\ntop-style-c3d10.inp --units mm --output .\runs
& .\.venv\Scripts\python.exe -m anvil preview-surface "C:\models\part.3mf" --output .\runs
& .\.venv\Scripts\python.exe -m anvil import-solidworks "C:\models\part.sldprt" --output .\runs
& .\.venv\Scripts\python.exe -m anvil import-solidworks "C:\models\assembly.sldasm" --output .\runs
& .\.venv\Scripts\python.exe -m anvil mesh-surface "C:\models\closed.stl" --units mm --mesh-size 0.04 --output .\runs
& .\.venv\Scripts\python.exe -m anvil import-ntop "C:\models\prepared.ntop" --inputs .\examples\ntop-export-inputs.json --export-name export.inp --timeout 300 --output .\runs
```

For IGES/BREP meshing, the geometry request's shape must match the selected CAD
format. Body indices are zero based. `--step` remains a compatible STEP source
option. INP/MSH/VTU imports do not execute source simulation commands or assume
material units. CAD inspection, mesh import and surface preview use the same
services in the desktop and CLI.
