# ANVIL 016 — 3D solids

Version 0.16.0 adds native **CalculiX 2.23**, **PyCCX 0.2.0**, and
**PyVista 0.49.1 / VTK 9.7.1**, ahead of the planned preCICE work.
The standalone desktop, CLI and future Oxcart host use the same services.
Existing SolidsPy, MYSTRAN and Elmer workflows remain available.

## Included workflow

- Box and axial cylinder primitives; single watertight STEP solid import from
  SolidWorks or another CAD program. Gmsh 4.15.2 runs in a separate bounded
  process, produces quadratic C3D10 tetrahedra, and names exterior CAD surfaces
  `face_<tag>`. Planar bounding faces also receive `xmin`, `xmax`, etc. aliases.
- SI coordinates, explicit STEP conversion unit, source SHA-256, mesh/CAD volume
  comparison, positive sampled quadratic Jacobians, conformity, connectivity,
  boundary membership and six rigid-body restraint checks.
- One isotropic material; homogeneous translational supports; nodal forces;
  consistent total surface vector forces; native inward pressure. Positive
  pressure acts into the body. Negative pressure applies suction. Node and
  element IDs in ANVIL are zero-based; face numbers and native IDs are one-based.
- Native displacement XYZ, reactions, six global stress components,
  principal/von Mises stress, unaveraged four-point C3D10 stress and energy.
- Independent kinematic/constitutive, force/moment balance, free-DOF residual,
  reaction-from-stress and strain-energy/external-work checks. Checks use DAT
  nodal values rather than lower-precision FRD displacements. Failed solves keep
  diagnostic files and never become a passing review archive.
- Verified solver-free reopen/copy, nodal and integration-point CSV, VTU export,
  PyVista rotate/pan/zoom, deformation scaling, field cycling, draggable clipping
  and sections, and nearest input-node probing. The viewer has its own process
  and event loop; it does not run in Tk's background computation thread.
- Three-to-five-level displacement studies using regenerated geometry, consistent
  end traction, the same material and benchmark boundary definitions. At least
  three native solves precede tolerance termination. A failed study retains all
  completed result folders. Refinement studies currently use the tension or
  cantilever presets, not arbitrary support/point-force remapping.

## Desktop

Launch `python -m anvil`, select **3D solids**, then:

1. Generate a box/cylinder or choose a STEP file and a practical mesh size in m.
2. Preview the volume mesh. CAD face labels correspond to the named-region lists.
3. Choose a fixed face and loaded face, material and total vector force or inward
   pressure. Click **Apply face supports and loads**. The tension benchmark button
   instead restrains axial motion on `xmin` while permitting Poisson contraction.
4. Select the CalculiX executable and solve. Inspect the physical checks, then
   open **View checked 3D results**. Right-click to probe the nearest original
   input node. `F` cycles fields, `C` clips, `S` sections, `R` resets the view;
   mouse controls rotate/pan/zoom. The deformation slider is a visualization scale.
5. Export CSV or VTU outside the immutable run folder. CSV preserves all native
   Gauss-point stresses; VTU carries nodal contours and each element's peak
   Gauss-point von Mises stress.

Editing an input field does not modify an existing model until an explicit Apply
or benchmark action. Apply replaces previous support/load assignments. **Add XYZ
force above to this node** adds a nodal force to the applied model. The desktop
can save/open typed model files for more detailed support/force assignments;
there is no raw JSON editing tab. The study button runs a separate, clearly
specified -100 N cantilever study from the current geometry controls.

## Windows checkout, dependencies and native runtime

```powershell
cd C:\src\Anvil
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-016-3d-solids
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-016-3d-solids
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil

if (-not (Test-Path .\.venv\Scripts\python.exe)) { py -3.12 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh,thermal,solids,viewer]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

& .\scripts\Install-CalculiX.ps1
if ($LASTEXITCODE -ne 0) { throw "CalculiX setup failed." }
$env:ANVIL_GMSH_TEST = "1"
$env:ANVIL_VIEWER_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest -ra
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
& .\.venv\Scripts\python.exe -m anvil acceptance-solids --require-native --output .\runs
if ($LASTEXITCODE -ne 0) { throw "3D native acceptance failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m anvil
```

The script downloads the actual upstream Windows archive, verifies its SHA-256,
extracts the runtime without admin rights, verifies `ccx_static.exe`, probes
version 2.23, and sets `ANVIL_CALCULIX_EXECUTABLE` in the current terminal.
It retains the upstream README and the rest of the distribution. Existing
unrecognized runtime files are not overwritten. On subsequent fresh terminals:

```powershell
$env:ANVIL_CALCULIX_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\calculix\2.23\ccx_static.exe"
cd C:\src\Anvil\structures\anvil
& .\.venv\Scripts\python.exe -m anvil
```

The pinned Windows download is
<https://www.dhondt.de/calculix_2.23_4win.zip>.
Archive SHA-256:
`87fc4e1721df37370ec67d0a244bb14f9bf804b0a95df49e2ae7369d30ec72e8`.
`ccx_static.exe` SHA-256:
`e18360eb32a5cd48f91a212c57069212cd8e27d2f798a599a78106bd0b3ecc1f`.
The official Linux executable returns code 201 for `-v`; the runner permits that
code only for the version probe. A normal solve must exit zero, report completion,
produce the bound native files and pass all physical checks.

The Windows installer and graphics workflow require user acceptance on Windows;
a passing Linux run does not certify a different executable or graphics driver.
The Windows archive and included README were inspected during implementation.
No native binary is committed to the repository.

## CLI and embedding

```powershell
$meshInfo = & .\.venv\Scripts\python.exe -m anvil mesh-solid .\examples\solid-box-geometry.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Volume meshing failed." }
$mesh = $meshInfo | ConvertFrom-Json
& .\.venv\Scripts\python.exe -m anvil solid-demo $mesh.mesh --mode cantilever --output .\solid-model.json
if ($LASTEXITCODE -ne 0) { throw "Solid model creation failed." }
$solveInfo = & .\.venv\Scripts\python.exe -m anvil solve-solid .\solid-model.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native solid solve failed." }
$run = $solveInfo | ConvertFrom-Json
& .\.venv\Scripts\python.exe -m anvil view-solid-run $run.directory
& .\.venv\Scripts\python.exe -m anvil export-solid-csv $run.directory --output .\exports
& .\.venv\Scripts\python.exe -m anvil export-solid-vtu $run.directory --output .\exports\solid-result.vtu
```

For STEP: `mesh-solid examples/solid-step-geometry.json --step path/to/part.step`.
The STEP header's units are honored by OpenCASCADE; `step_units` selects the
explicit conversion unit before ANVIL converts coordinates to metres. Imported
assemblies/multiple solids and open surfaces are rejected. Face tags belong to
that meshing result; changing CAD topology requires reviewing the assignments.

Host API boundaries:

| Task | API |
| --- | --- |
| Geometry / model contracts | `SolidGeometry`, `SolidMesh`, `SolidCase` |
| Mesh | `mesh_solid(geometry, output, step_file=...)` |
| Native solve / export | `solve_solid(case, output, executable=...)`, `export_solid_input(...)` |
| Verified review / copy / CSV | `read_solid_run`, `copy_solid_run`, `export_solid_csv` |
| Viewer / VTU | `solid_viewer.launch_solid_viewer`, `export_solid_vtu` |
| Mesh studies / acceptance | `solid_studies.run_solid_study`, `solid_acceptance` |

`import anvil` loads none of PyCCX, Gmsh, PyVista/VTK, Tk or Matplotlib and does
not probe installed native solvers. 3D solving and reopening native archives
require `.[solids]`; visualization/VTU additionally requires `.[viewer]`.

## Qualification and limits

The native Linux CalculiX 2.23 batch passed tension/pressure against `FL/(EA)`
and uniform axial stress, and a three-mesh cantilever against Euler–Bernoulli
bending plus Timoshenko shear (5% reference criterion; 2% final mesh-change
criterion). Initial observed cantilever difference: 1.32%; final mesh change:
0.13%. Also exercised: single-body millimetre STEP scaling, curved-cylinder
native solve, mixed six-component stress output, solver-free archive reopen,
CSV/VTU roundtrip, clipping/slicing/deformation and offscreen rendering.
The pre-existing 015 full Windows batch passed all ten checks before this PR.

Each native solid solve uses a fixed `2e-4` relative check threshold accounting
for DAT printed precision; archives cannot override that threshold on reopen.
Native source-format fixtures are pinned to LF by .gitattributes so Windows
checkout newline conversion cannot change their exact deck bindings.
These consistency checks and benchmarks are not universal accuracy/error bounds.
Stress location and shear convention are recorded explicitly. The model is
bounded to 30,000 nodes / 12,000 C3D10 elements, one connected body, one isotropic
material with Poisson ratio <= 0.49, zero prescribed support displacement, and
small-displacement linear statics. No contact, plasticity, dynamics, buckling,
large deformation, assemblies, curved-shell formulation or coupled preCICE solve
is claimed. Quadratic Jacobians are sampled, not a proof of global CAD validity.

Two PyCCX 0.2.0 compatibility corrections are intentional and regression-tested:

- Gmsh tetrahedron10 nodes 9/10 are swapped into CalculiX/VTK edge order. The
  upstream TET10 identity mapping is not used.
- Three-dimensional von Mises is computed from the full stress tensor with the
  correct square-root factor; upstream `calculateVonMises` is not used. DAT
  stress/strain order `xx,yy,zz,xy,xz,yz` is normalized to `xx,yy,zz,xy,yz,zx`.
  PyCCX's duplicate comma in `NodalResult('ALLN')` deck output is normalized.

Upstream references: [PyCCX](https://github.com/drlukeparry/pyccx),
[CalculiX 2.23](https://www.dhondt.de/),
[Gmsh API](https://gmsh.info/doc/texinfo/gmsh.html),
[PyVista](https://docs.pyvista.org/), [VTK](https://vtk.org/).
See [third-party notices](../THIRD_PARTY_NOTICES.md) for component licenses.
preCICE's CalculiX participant adapter has separate runtime/version requirements;
this standalone 2.23 integration does not qualify that adapter.

## Windows nested study paths

The user's first Windows run passed tension and pressure, then the pytest
cantilever process exited 2 from a deeply nested temporary archive. The same
complete native batch passed immediately under the shorter project runs path
(report `solid-acceptance-20261020T234902.374411Z-00445605`). Windows native
execution now uses a unique short temporary working directory. Native inputs,
outputs and logs are copied into the requested archive on both success and
failure before the temporary job is removed. A copy failure retains the execution
directory and records its path, preserving diagnostics. `ANVIL_CALCULIX_WORK_ROOT`
can select another short writable root. Physical checks/tolerances are unchanged.
Native acceptance exercises this execution policy with a deep archive root.

The subsequent Windows 017 run exposed the same restriction at Gmsh process
creation (WinError 267), before CalculiX ran. Both native stages now share the
bounded workspace service. Gmsh stages its request and STEP source in a private
short job under `%TEMP%\anvil-gmsh`; `ANVIL_GMSH_WORK_ROOT` can select a different
short root. Both its subprocess working directory and worker directory argument
use this job. Meshes, inputs and logs are copied back into the requested archive
on success and failure. Simulated Windows launch rejection and real primitive,
STEP import and complete native solid acceptance cover the meshing path.
