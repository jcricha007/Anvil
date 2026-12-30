# ANVIL — Structural Analysis Workbench

Start with the [build plan](docs/BUILD_PLAN.md) and [capability audit](docs/CAPABILITY_AUDIT_2026-12-30.md) for VALINOR, independent structural work and pressure dependencies.
The [December 9 capability index](docs/CURRENT_CAPABILITIES.md) records earlier acceptance evidence.
The [December 8 code review](docs/REVIEW_2026-12-08.md) preserves the original
defects and debugging priorities as a historical record.

Linked CFD loading, source identity, reruns and current validation:
[WHISPER-to-ANVIL workflow in SKYFALL](docs/SKYFALL_WHISPER_HANDOFF.md).

Direct aircraft CAD meshing: [Vulcan acceptance](docs/VULCAN_CAD_ACCEPTANCE.md).
Compare verified pressure loads and governing stress/displacement cases:
[pressure-case envelopes](docs/PRESSURE_CASE_ENVELOPES.md).

## Preview an aircraft before meshing

In **01 Geometry**, use **Choose CAD...** to open STEP, IGES or BREP. SKYFALL
also previews a new HELIX structural STEP on handoff and restores pre-mesh
CAD drafts. The bundled Vulcan startup wireframe remains available without
a native job. **Inspect CAD bodies** refreshes the display after changing
CAD settings. Inspection runs in the background using the 3D workbench runtime.

Select **Shaded**, **Shaded with edges** or **Wireframe** above the view.
Check or uncheck bodies in Geometry to control visibility. Click a solid in
the viewport or select a **CAD body** to choose one for analysis. Open
surfaces are visible for inspection only. If tessellation fails or exceeds
128 solids, 50,000 faces or 500,000 display triangles, review the diagnostic
and any available bounding boxes.

Open **02 Mesh** and click **Generate volume mesh** to mesh the selected
closed solid. The progress bar tracks native stages, not elapsed-time estimates.
The resulting **Structural mesh** view supports FE face selection. Switch back
to CAD to compare the geometry. Display triangles never enter the solver.

## Guided 3D workbench and WHISPER evidence review

Open the 3D workbench in SKYFALL, with `anvil-3d`, or from **3D solids** on the
desktop. Use the stage bar to move between tasks. The banner suggests the next
step for the current model.

1. **Geometry** shows the aircraft and lets you select a solid.
2. **Mesh** shows the selected body, mesh size, meshing options and quality
   checks. Regenerating the mesh clears existing supports and loads.
3. **Setup** contains material properties, face restraints and loads. Pick a
   face in the view or model tree. Choose vector force or inward pressure,
   or apply a compatible WHISPER pressure field.
4. **Solve** shows the assignment counts and groups the analysis type with
   the CalculiX executable. Modal analysis requires density and an unloaded
   model. **Clear loads (keep supports)** removes the loads from the active case.
5. **Results** opens automatically for checked static, modal and buckling runs.
   Inspect contours or mode shapes and export CSV or VTU. The static summary
   reports the unaveraged integration-point stress peak. Nodal contours use
   extrapolated, averaged values. Nonlinear runs retain their increment viewer.

Expand **Model tree** or **Details** as needed. **More** includes import,
nTop, nonlinear settings, coupling and **Reset layout**. Use **Find tools**
(Ctrl+K) to search commands, including those listed under the former File
menu in older release notes. F11 toggles viewport focus. Ctrl+O and Ctrl+S
open and save models.

**Exchange > Review WHISPER exported run** replays a retained WHISPER export and
shows its source identity, numerical status and coefficients without changing
the structural model. It requires WHISPER in the same environment and does not
map CFD pressure loads. See the [UI review and integration roadmap](docs/UI_WORKFLOW_REVIEW_2026-11-16.md).

## SKYFALL structural preparation

Explicitly edit materials and load cases on an unchanged accepted structural
mesh, preserve a separate model copy, and register its source-linked artifact.
No solver or engineering qualification. See
[workflow, limits and recovery](docs/SKYFALL_STRUCTURAL_PREPARATION.md).

## SKYFALL structural evidence

Protocol 1 bounded structural-project and archive inspection exposes recorded
facts without launching a solver or claiming physical qualification. See
[scope, limits and remaining readiness gates](docs/SKYFALL_STRUCTURAL_EVIDENCE.md).

## ANVIL 035: forced structural histories

Apply a time-varying force to a constrained elastic solid with modal damping,
review checked displacement/velocity/stress histories, and compare 6/12/20 retained
modes on the same mesh. Native fields, work/energy checks and CSV/VTU exports
share the same replayable archive. Peaks are explicitly sampled values;
mode-count acceptance does not establish time or mesh independence.
[Scope, references and Windows validation](docs/ANVIL_035_FORCED_DYNAMICS.md) ·
[Force history](examples/forced-response.json) ·
[Mode-count study](examples/forced-mode-study.json).
Use **File → Forced structural histories** or **File → Forced-response mode-count studies**.
Validate with `scripts/Test-ForcedDynamics.ps1 -DesktopChecks -NativeChecks -Launch`.

## ANVIL 034: transient thermal histories

Run time-dependent 3D conduction with per-body density and heat capacity,
prescribed temperature/flux/source/ambient histories, and checked storage and
energy budgets at every step. Review physical times in 3D, export CSV/VTU and
compare three timestep resolutions on exactly one mesh.
[Scope, native references and Windows validation](docs/ANVIL_034_TRANSIENT_THERMAL.md) ·
[Heating/cooling example](examples/transient-thermal-bar.json) ·
[Timestep study](examples/thermal-timestep-study.json).
Use **File → Transient thermal histories** or **File → Thermal timestep studies**.
Validate with `scripts/Test-TransientThermal.ps1 -DesktopChecks -NativeChecks -Launch`.

## ANVIL 033: Poisson contact and sensitivity studies

Review uniform lateral expansion in equal-modulus contact blocks, compare three
meshes at fixed penalty stiffness, then compare three penalties on the finest
mesh. Checked archives, target-history plots, child review and CSV exports keep
mesh sensitivity separate from penalty compliance.
[Scope, criteria and Windows validation](docs/ANVIL_033_CONTACT_STUDIES.md).

## ANVIL 032: planar frictionless contact

Close and reopen a gap between separately meshed elastic blocks, review contact
pressure and physical gap, and export checked load history and spatial results.
The qualified scope is axial, zero-Poisson planar contact with explicit penalty
stiffness; arbitrary CAD assembly contact remains future work.
[Workflow, limits and Windows qualification](docs/ANVIL_032_FRICTIONLESS_CONTACT.md) ·
[Example recipe](examples/planar-contact.json).

## ANVIL 031: local refinement and mesh quality

Generate a box mesh with finer elements near a selected face, inspect C3D10
quality in the workbench and export per-element measurements. Face density and
the structural response are checked in a native benchmark.
[Workflow and Windows qualification](docs/ANVIL_031_MESH_REFINEMENT.md) ·
[Example recipe](examples/refined-box.json).

## ANVIL 030: prescribed-displacement projects

Combine prescribed translations and forces in reusable linear elastic load cases.
Mesh-bound named selections, per-body material and conforming-bond editing,
reaction curves, moving-support work checks, portable native archives and checked
CSV/VTU exports are available from the 3D workbench File menu.

Start with [the project example](examples/structural-project.json).
[Scope, conventions and Windows validation](docs/ANVIL_030_STRUCTURAL_PROJECTS.md).
[Open-source resource decisions and next milestones](docs/OPEN_SOURCE_PATH_2026-11-02.md).
Validate with `scripts/Test-StructuralProjects.ps1 -DesktopChecks -NativeChecks -Launch`.
Windows review confirmed extension, mixed actuator reactions, displacement and uniform stress before PR #301 merged.

## ANVIL 029: checked elastic prestressed modes

Run modal analysis about a separately checked nonlinear elastic equilibrium,
including stress stiffness, physical preload deformation, native participation
and checked replay/export. Both perturbation stages reproduce the source state;
an independent elastic tangent audit and bounded positive-definiteness check
refuse inconsistent or unstable results. Scope: straight-sided C3D10, dead loads,
unchanged homogeneous supports, no plasticity, at most 3,000 free DOFs and 1%
principal Green strain. [Scope, evidence and Windows validation](docs/ANVIL_029_PRESTRESSED_MODAL.md).

Use [the prepared request](examples/prestressed-modal.json) or bind a checked
elastic nonlinear archive through the File menu. Validate with
`scripts/Test-PrestressedModal.ps1 -DesktopChecks -NativeChecks -Launch`.


## ANVIL 028: modal participation and mesh tracking

Checked modal runs now expose translational participation, effective and cumulative
mass, and mass-normalized VTU vectors. The physical mesh mass and CalculiX
free-DOF reference mass are labelled separately. Prepared box studies track modes
and repeated-mode subspaces across three to five meshes, replay every native
child, and expose frequency/mass sensitivity through Qt review and CSV export.

[Scope, conventions, benchmarks and Windows acceptance](docs/ANVIL_028_MODAL_STUDIES.md).
Examples: [rectangular cantilever](examples/modal-study-cantilever.json) and
[square-section paired modes](examples/modal-study-square.json). Run/open studies
from the 3D workbench File menu. Windows gate: `scripts/Test-ModalStudies.ps1`.
Elastic prestressed modal is added by 029; bounded contact, transient thermal and forced modal response follow in 032–035.

## ANVIL 027: sequential 3D thermoelasticity

Version 0.27.0 transfers a checked Elmer temperature field to the identical
CalculiX C3D10 mesh and body partition. Each body has its own elastic material
and expansion coefficient; one common initial stress-free temperature is explicit.
Thermal expansion and mechanical loads are checked together against native
strain/stress, body/interface equilibrium and the thermal energy-work identity.
Portable results embed the thermal evidence and support temperature, displacement,
unaveraged IP stress/strain review and CSV/VTU export.
Use `prepare-thermoelastic-solid` with `examples/thermoelastic_composite.json`,
then **File → Run sequential 3D thermoelastic request** in the workbench.
[Scope, nine native benchmarks and Windows acceptance](docs/ANVIL_027_THERMOELASTIC_SOLIDS.md).
This is one-way, small-strain elasticity on the same mesh. Different per-body
stress-free reference temperatures, remesh interpolation, plastic thermal response
and two-way thermomechanical coupling remain separate qualifications.

## ANVIL 026: steady 3D thermal conduction

Version 0.26.0 adds Elmer 26.2 solid conduction with per-body conductivity,
volumetric heating, prescribed temperature, inward heat flux and convection.
Checked results include body/global heat balance, interface heat transfer,
Kelvin temperature fields, recovered integration-point flux, and CSV/VTU export.
Use **File → Run 3D steady thermal request** with
`examples/thermal_composite_bar.json` or `examples/thermal_source_convection.json`.
Elmer selection is separate from the structural CalculiX executable.
[Scope, native evidence and Windows acceptance](docs/ANVIL_026_THERMAL_SOLIDS.md).
This is steady isotropic conduction with perfect thermal interfaces; transient
heat, radiation and contact resistance remain planned; 027 adds sequential 3D thermal expansion.

## ANVIL 025: conforming bonded assemblies

Version 0.25.0 adds 2–8 bodies with separate elastic materials and explicit
shared-node perfect bonds. Native checks now include transmitted interface forces
and force/moment balance for every body. Prepared bar/case JSON runs in the desktop
with cancellation, checked body/bond tables, body/displacement/IP-stress views,
and CSV/VTU export. Use **File → Run bonded assembly request** with
`examples/bonded-bar.json`.
[Scope, native evidence and Windows acceptance](docs/ANVIL_025_BONDED_ASSEMBLIES.md).
This increment covers matching bonded meshes; contact and nonmatching ties remain
future work. Thermal and modal assembly analysis are not added by this release.

## ANVIL 024: nonlinear mesh and load-increment sensitivity

Version 0.24.0 adds separate mesh and load-increment studies for generated
box/cylinder tension and cantilever presets. A physical end-displacement monitor
stays comparable across remeshes. Checked archives distinguish completed solves
from met sensitivity tolerances, retain each native child, and reopen in a
plot/table review with child spatial inspection and CSV export.
[Scope, native evidence and Windows acceptance](docs/ANVIL_024_NONLINEAR_STUDIES.md).
In the 3D workbench, use **File → Run nonlinear sensitivity request** with either
`examples/nonlinear-study-elastic.json` or `examples/nonlinear-study-plastic.json`.

## ANVIL 023: nonlinear spatial results and response history

Version 0.23.0 adds increment-linked deformed displacement views, unaveraged
integration-point stress/plastic-strain markers and exact probes, a physical
deformation-Jacobian view, and selectable node/load response histories.
Open **Spatial results → Open 3D increment view** in a checked nonlinear review.
[Scope and Windows acceptance](docs/ANVIL_023_NONLINEAR_RESULTS.md).
[USD BRep assessment](docs/USD_BREP_ASSESSMENT.md) records a conditional future
CAD exchange adapter; it is not added as a dependency.

## ANVIL 022: nonlinear desktop workflow

Version 0.22.0 adds nonlinear request editing, save/reopen, input export,
background solve/cancel, and checked increment review in the 3D workbench.
The shared CalculiX 2.23 solver and archive gates remain authoritative.
[Workflow and Windows acceptance](docs/ANVIL_022_NONLINEAR_WORKFLOW.md).
See the [October capability audit and roadmap](docs/ROADMAP_2026-10-28.md)
and review of all 66 starred repositories (`docs/STARRED_REPOSITORIES_2026-10-28.md` in OXCART).

ANVIL 021 (merged PR #238) added the independent checked nonlinear archive
dialog. 022 connects authoring and execution to that review; 023 adds spatial
results. These increments do not add contact or general failure prediction.

## ANVIL 020: nonlinear static foundation

Version 0.20.0 added native CalculiX large-deformation statics, isotropic plastic hardening, automatic load increments, convergence diagnostics, independently checked equilibrium at every increment, immutable replay and CSV/VTU exports through CLI/API. [Scope, benchmarks and Windows tests](docs/ANVIL_020_NONLINEAR_STATIC.md). Desktop authoring is now provided by 022.

## ANVIL 019: native modal and linear buckling analysis

Version 0.19.0 adds constrained unloaded modal frequencies, signed linear buckling factors, normalized shape review/animation, immutable archives and CSV/VTU exports. [Scope, numerical evidence and Windows acceptance](docs/ANVIL_019_EIGENANALYSIS.md). ANVIL fidelity is the current priority; Whisper linking is deferred.

ANVIL is an independently installable desktop and command-line FEA application
inside Project Oxcart. Version 0.27 combines original application code with the
MIT-licensed **SolidsPy 1.1.0.post1** solver and a separately installed **MYSTRAN 19.0.0** executable. It does not require the aircraft
workflow, Whisper, Prometheus, SolidWorks, or a separate Oxcart installation.

**Current version: 0.35.0.** See [ANVIL 035](docs/ANVIL_035_FORCED_DYNAMICS.md) for forced modal response and mode-count studies, [ANVIL 034](docs/ANVIL_034_TRANSIENT_THERMAL.md) for transient thermal histories, [ANVIL 033](docs/ANVIL_033_CONTACT_STUDIES.md) for contact sensitivity studies, [ANVIL 030](docs/ANVIL_030_STRUCTURAL_PROJECTS.md) for displacement-controlled projects, [ANVIL 029](docs/ANVIL_029_PRESTRESSED_MODAL.md) for checked elastic prestressed modes and [ANVIL 028](docs/ANVIL_028_MODAL_STUDIES.md) for modal participation and refinement tracking, [ANVIL 027](docs/ANVIL_027_THERMOELASTIC_SOLIDS.md) for sequential thermoelasticity and [ANVIL 019](docs/ANVIL_019_EIGENANALYSIS.md) for eigenanalysis. Previous batch [ANVIL 018](docs/ANVIL_018_INTERCHANGE.md) adds
STEP/IGES/BREP inspection and body selection, FE mesh/nTop INP interchange,
STL/OBJ/PLY/3MF inspection and closed-shell volume meshing, experimental
SolidWorks part/assembly and prepared nTop Automate export bridges, and
exchange/schematic contracts for a future shared Oxcart workflow.
The standalone 3D workbench, CLI and host-facing services use the same APIs.

[ANVIL 016: 3D solids](docs/ANVIL_016_3D_SOLIDS.md)
adds PyCCX / native CalculiX 2.23, box/cylinder/STEP volume meshes, quadratic
C3D10 linear statics, verified stresses/reactions/energy, mesh studies, and a
separate PyVista/VTK viewer with clipping, sections, node probing and VTU export.
The 016 services remain available independently with `solids,viewer`; the new
embedded desktop uses `workbench3d`. The user passed the standalone 016 Windows
native batch. A nested pytest workspace failure was addressed in #157; its
Windows rerun and embedded desktop acceptance passed before PR157/160 merged. New 018 import formats and the experimental SolidWorks bridge have their own acceptance gates.

The [015 batch](docs/ANVIL_015_BATCH.md) supplies beam section recovery, general
planar frames, flat bending shells, native Elmer conduction/thermal expansion,
and conservative one-way pressure/temperature transfer. The user confirmed all
ten native Windows batch checks passed before merge. These services remain
available through **Engineering**, the CLI and host-facing APIs. 017 adds an experimental preCICE
protocol foundation; production coupled
FE/CFD participants remain future work.

[014 saved beam review](docs/ANVIL_014.md) remains compatible with nodal-only
013 archives; new beam runs may include signed local forces and combined normal
stress. The existing membrane case/result schema and default SolidsPy solver
remain supported. Gmsh and Elmer are optional; native executables are installed separately.

[008 element checks](docs/ANVIL_008.md), [007 native nodal checks](docs/ANVIL_007.md),
[006 input export](docs/ANVIL_006.md), [005 saved-run review](docs/ANVIL_005.md),
[004 project studies](docs/ANVIL_004.md), [003 mesh projects](docs/ANVIL_003.md),
and [002 plate studies](docs/ANVIL_002.md) remain available.
See the [historical build pathway](docs/BUILD_PATHWAY.md) for the earlier integration sequence.
See [macOS setup](docs/MACOS_SETUP.md) for Mac Terminal commands. Native Mac
acceptance remains to be completed. Existing case/result schema 1.0 is preserved. Study requests/reports now use 1.1;
legacy 1.0 request files normalize to 1.1 with the SolidsPy default.

## Implemented capabilities

- Standalone Tk desktop workbench with plate inputs, case open/save,
  constrained-node/load display, mesh preview, deformation view, displacement
  contours, unsmoothed von Mises/component stress and strain contours, and
  element probing with actual solver provenance.
- CLI for case creation, validation, solving, mesh/project interchange, schema output, and integration status.
- Optional direct Gmsh geometry generation: **Mesh project → Generate geometry (Gmsh)**
  or `mesh-geometry`. Install `.[gmsh]` explicitly. Native meshing runs in an
  isolated child with timeout/output limits; recipes, meshes and diagnostics are retained.
- Gmsh MSH 2.2 ASCII import with explicit source units, named node/edge/element regions,
  coordinate selection, and saved projects. Named edge total forces, edge tractions,
  and forces per node compile into the existing solver case.
- A versioned, strict SI case contract for arbitrary counterclockwise TRI3 meshes,
  one isotropic material, uniform thickness, nodal forces, and zero displacement supports.
- SolidsPy or MYSTRAN-backed linear static **2D plane stress**. ANVIL does not implement
  a replacement FE stiffness formulation or linear solver.
- Rectangular cantilever and axial tension builders with consistent end-edge loads.
- Support/mesh checks, finite-result checks, free-DOF residual and global force/moment
  equilibrium checks. Repeated nodal loads accumulate; loads on supports produce reactions.
- Unique run folders with input JSON, result JSON, node/element CSV, case SHA-256,
  backend/application versions, and a file-checksum manifest.
- MYSTRAN SOL 1 membrane input export with an ID map, formatting audit, source case,
  optional project and checksums. Export requires no native MYSTRAN installation.
- Selectable native MYSTRAN solves with physical consistency checks, retained diagnostics,
  native displacement/stress/strain results and ordinary portable result exports.
- Experimental native MYSTRAN nodal acceptance checks from case/project CLI commands
  and the public API. The executable is selected explicitly and installed separately.
- `--elements` extends the native check to stress/strain and emits a reopenable
  experimental native review run only when all nodal and element checks pass.
- Verified reopening of exported runs through the desktop or solver-free `inspect-run` command.
- A documented inventory of the 17 FEA and CFD-to-FEA repositories in the supplied
  spreadsheet, plus direct Gmsh outside that sheet, with implemented, planned,
  deferred, and restricted status.
- Generated-plate and imported-project mesh studies with explicit response tolerance/limit/cancellation
  status, signed displacement components, spatial stress summaries, and full
  per-level archives. Peak stress remains separate from response convergence.

## Windows PowerShell — first run or PR verification

Check out the ANVIL PR branch in the repository first, then run:

```powershell
cd C:\src\Anvil\structures\anvil

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    py -3.12 -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
& .\.venv\Scripts\python.exe -m pytest
& .\.venv\Scripts\python.exe -m anvil integrations
& .\.venv\Scripts\python.exe -m anvil validate .\examples\tension.json
& .\.venv\Scripts\python.exe -m anvil solve .\examples\tension.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil converge .\examples\cantilever-study.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil
```

No activation script is required. Keep this environment separate from Oxcart and
Whisper: SolidsPy currently pins the legacy `meshio==3.0` dependency. ANVIL uses
an original bounded Gmsh reader; it does not use meshio file import or
SolidsPy's easygui interface.

## Future launches

```powershell
cd C:\src\Anvil\structures\anvil
& .\.venv\Scripts\python.exe -m anvil
```

`python -m anvil gui` and `anvil-gui` also open the desktop. Python's Tk support
must be installed (included with standard python.org Windows installations).
The headless core/CLI can be installed with `pip install -e .` and used without
Tk, Matplotlib, or SolidsPy; add `.[solidspy]` to run analyses and `.[gui]` for views.
Solving never installs or downloads a backend automatically.

## Workbench use

1. In **Plate builder**, set dimensions, modulus, Poisson ratio, end force, and mesh divisions.
2. Select cantilever or tension, then **Generate plate → replace current case**.
3. Use **Validate / preview**, then **Solve · SolidsPy**.
4. Choose a result field and deformation multiplier. The undeformed outline remains
   visible, and reported results always use the physical displacement, regardless of view scale.
5. **Export run** creates a new folder under the chosen parent directory.

**Open run** restores an exported single-run folder after manifest and data checks,
including the stored result, filter distance and optional mesh project. It does
not solve again. Full-study archives contain individually openable runs under
`levels/`.

**Open case** accepts the same JSON format as the CLI; **Save case** writes the
current case to a JSON file. The desktop input tabs are **Plate builder**,
**Mesh project** and **Mesh study**. For custom cases, edit a JSON file externally
and reopen it. The integration inventory remains available through
`python -m anvil integrations`.

Plate-builder values create a new case only when **Generate plate** is clicked.
Solve, validate, save and MYSTRAN input export use the current generated,
opened or compiled case.

Use **Mesh project** to import a Gmsh mesh or open a saved mesh project, inspect
named regions, assign supports/loads, and build a new analysis case. Try
`examples/tension-mesh-project.json` first. See the [003 acceptance guide](docs/ANVIL_003.md)
for the full desktop and CLI workflow.

Use **Mesh study → Run mesh study** to refine the generated plate automatically.
For a compiled imported project, the same tab offers uniform triangle refinement
and signed mean ux/uy monitoring on a named edge region. Node groups remain
discrete; edge groups follow refinement. See the [004 acceptance guide](docs/ANVIL_004.md).
After completion, choose **Load finest completed result** to inspect that mesh,
or **Export full study** to preserve all levels. Studies retain the base case
until a finer result is explicitly loaded. Their response tolerance does not
certify peak stress. See the [002 acceptance guide](docs/ANVIL_002.md).

## Command line

```powershell
python -m anvil demo .\runs\my-cantilever.json
python -m anvil demo .\runs\my-tension.json --mode tension
python -m anvil validate .\runs\my-cantilever.json
python -m anvil solve .\runs\my-cantilever.json --output .\runs
python -m anvil converge .\examples\cantilever-study.json --output .\runs
python -m anvil solve .\examples\cantilever.json --support-band 0.02 --output .\runs
python -m anvil import-mesh .\examples\tension-regions-mm.msh --units mm --output .\runs\mesh.json
python -m anvil solve-project .\examples\tension-mesh-project.json --output .\runs
python -m anvil converge-project .\examples\tension-project-study.json --output .\runs
python -m anvil converge-project .\examples\l-bracket-project-study.json --output .\runs
python -m anvil inspect-run /path/to/exported-run
python -m anvil integrations --json
python -m anvil schema
```

`demo` refuses to overwrite an existing file unless `--overwrite` is explicit.
`solve` always creates a unique child directory. CLI validation/solve failures
return exit code 2. `validate` checks the case contract and support rigid modes;
the actual solve additionally checks numerical equilibrium and mechanisms.

## Embed in a future application

```python
from anvil import solve_case
from anvil.io import read_case, export_run

case = read_case("structures-case.json")
result = solve_case(case, backend="solidspy")
run = export_run(case, result, "analysis-runs")
```

The core returns typed data and opens no windows. Hosts can inject an object
implementing `SolverBackend.solve(case)`. The optional `AnvilWorkbench(parent)`
can mount in a Tk host without owning its event loop. A future Qt/web/aircraft UI
can call the same core service instead of embedding Tk.

## Present limits

The main case/result contract is linear XY TRI3 plane stress. The separate 015
engineering records add planar rectangular-section frames, flat bending shells,
steady thermal conduction and sequential plane-stress thermal expansion. New
native engineering scope is experimental pending its native acceptance gate.
MYSTRAN 19.0.0 and ElmerSolver 26.2 are installed separately; runtime failure
retains diagnostics. One-way pressure/temperature transfer is available; preCICE
and two-way CFD coupling remain future work.

Separate 016–022 contracts support CAD/STEP import, C3D10 3D solids,
constrained unloaded modal and linear buckling analysis, and bounded nonlinear
large-deformation/isotropic-hardening statics. These capabilities do not extend
the original TRI3 contract. Curved shells, composites, general failure
prediction, thermal/plastic prestressed modal, remeshed 3D thermoelastic
response, base excitation and general direct structural dynamics remain planned. 030 adds bounded
prescribed translations, 032–033 add planar contact and 034 adds transient
conduction; 035 adds initially resting forced modal response under its separate contract. 026 adds a separate steady 3D
thermal contract with checked heat budgets and prepared-request desktop execution. Gmsh geometry generation supports the
documented recipes. See [015 limits](docs/ANVIL_015_BATCH.md) for the separate
native engineering budgets and numerical checks, and the current roadmap for
the later contracts and their acceptance boundaries.
Mesh studies use the selected solver. All completed levels must report the same
backend and version; partial failure is retained and never claims convergence.
No fallback solver runs if MYSTRAN is missing or a native check fails.

The main plane-stress case describes in-plane behavior. Plate bending requires
the separate flat-shell record with bending/shear properties and rotations. Clamp/load stress
peaks need mesh and boundary-condition assessment; a global maximum stress is
not a design allowable. Check mesh convergence and engineering assumptions.
The first-release resource limit is 20,000 nodes / 40,000 triangles.

## Validation and further development

`python -m pytest` includes exact axial tension/constant-strain patch checks,
thickness/load scaling, duplicate and support loads, small SI geometry,
translation invariance, zero load/all-fixed cases, a loaded mechanism,
cantilever refinement toward a slender-beam reference, export provenance,
CLI error paths, and headless result plotting.

002 adds an independent textbook CST assembly comparison, mesh-study physics and
stop conditions, spatial stress-mask checks, signed contour rendering, study
archive checks, and real withdrawn-Tk workflow tests. The Tk tests skip when a
display is unavailable and run as part of the same `python -m pytest` command on
a normal Windows desktop.

003 adds nonuniform imported-mesh load integrals, an exact imported tension patch,
unit/format validation, project provenance, named-region rendering, and desktop
project workflow checks. 004 adds uniform refinement for imported named-region projects, consistent load
reintegration, source/refinement lineage, physical convergence checks and full
study archives. Plain case JSON still has no inferred refinement recipe.

005 adds manifest-verified result restoration, document-type guidance, stable
roundoff-scale history rendering, native Tk fonts and macOS setup instructions.
The full desktop suite must still pass on the target Mac and Windows machines.

006 adds large-field deck/ID/support/load/property checks, precision-loss rejection,
project provenance and independent textbook CST solutions assembled from serialized
cards. These checks validate input mapping, not native MYSTRAN behavior.

007 adds strict source-format F06/PCH fixtures, actual subprocess fault/timeout tests
and optional real-executable tension, cantilever and imported-project acceptance
tests. Native tests skip unless `ANVIL_MYSTRAN_EXECUTABLE` is explicitly set.
Passing mocked process tests does not certify MYSTRAN. See the
[Windows native acceptance steps](docs/ANVIL_007.md#windows-acceptance).

008 adds strict paired-fiber table checks, independent tensor-rotation/shear tests,
CST kinematic/constitutive/internal-force/energy checks and gated native-review
archives. Four additional real native element benchmarks run only with the
explicit native executable environment variable.

The repository includes a **manual-only** `anvil-ci.yml` workflow, with one job,
a timeout, and concurrency cancellation. This change adds no automatic CI runs.
Linux headless validation does not replace a Windows desktop acceptance run.

See [architecture and development roadmap](docs/ARCHITECTURE.md),
[integration review](docs/INTEGRATIONS.md), [all spreadsheet repository decisions](docs/REPOSITORY_DECISIONS.md), and
[third-party notices](THIRD_PARTY_NOTICES.md).


## Native MYSTRAN solving

Select `mystran` in the desktop Solver menu. Use **Select MYSTRAN executable**
or set `ANVIL_MYSTRAN_EXECUTABLE` before launching. Click **Solve**, inspect
the native contours, then **Export run**; the result summary identifies the actual
solver even if the next-solve selection changes. No extra input tabs are added.

```powershell
$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
& .\.venv\Scripts\python.exe -m anvil solve .\examples\tension.json --backend mystran --output .\runs
& .\.venv\Scripts\python.exe -m anvil solve-project .\examples\l-bracket-mesh-project.json --backend mystran --output .\runs
```

Both commands support `--executable PATH` and `--timeout SECONDS` for MYSTRAN.
The host API accepts `solve_case(case, backend="mystran")` using the environment,
or an injected `anvil.backends.mystran.MystranBackend(executable=..., timeout_s=120,
diagnostics_root=...)`. Native solving requires only the core dependencies; the
`solidspy` extra is needed for cross-solver checks and SolidsPy studies; native
studies do not import or run SolidsPy.
See [009](docs/ANVIL_009.md) for diagnostics, scope and native acceptance.


## Selected-solver mesh studies

In the desktop choose a Solver, then Run mesh study. The button identifies the
next solver, while completed plots, level tables/archives and results retain
the solver that actually ran. Stop after current solve retains completed levels.
If a solve fails, the completed portion remains available through Load finest
completed result and Export full study. A failure is never a tolerance-met claim.

```powershell
& .\.venv\Scripts\python.exe -m anvil converge .\examples\cantilever-mystran-study.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil converge-project .\examples\l-bracket-project-study.json --backend mystran --output .\runs
```

`--backend` overrides the solver in a study request without editing the source
file. Native studies also accept `--executable` and per-level `--timeout`; no
executable path or launch argument is stored in portable study recipes. A failed
study archives its completed portion, prints `stop_reason: solver_failed` and
returns exit code 2. See [010](docs/ANVIL_010.md) for schema and acceptance details.


## Component contours and element inspection

Select Stress XX/YY, Shear stress XY, Strain XX/YY or Engineering shear strain XY.
These are signed global XY element fields with flat shading, stress in MPa and
strain in microstrain. Native fields retain their printed precision; no nodal
averaging or neighboring-element smoothing is introduced.

With Probe elements enabled, click inside a solved triangle. The orange outline
and Element probe output show zero-based ANVIL element/node IDs, reference
centroid/area, raw stress/strain, engineering shear, von Mises and nodal displacement.
Selection follows the displayed deformation. Pan/zoom temporarily suspends
probing; Clear probe removes the selection. The three input tabs remain unchanged.

```powershell
& .\.venv\Scripts\python.exe -m anvil probe-run "PATH-TO-EXPORTED-RUN" --element 0
```

`probe-run` verifies the archive and reads SI values without importing/launching a
solver or GUI. It works for existing SolidsPy and MYSTRAN run archives.

## Generate a mesh from geometry

```powershell
& .\.venv\Scripts\python.exe -m pip install -e ".[gmsh]"
& .\.venv\Scripts\python.exe -m anvil mesh-geometry .\examples\plate-hole-geometry.json --output .\runs
```

The JSON response identifies `mesh-project.json`. Open that file in **Mesh project**,
review material/thickness and Conditions, then **Build analysis case** and solve.
Alternatively use `solve-project` with that project path. The recipe uses metres
and stores the named supports/loads. A complete generation folder retains the
recipe, native geometry/mesh, logs, version checks, area checks and file hashes.

Curves are approximated by straight TRI3 edges. Existing uniform midpoint refinement
preserves those edges; remesh the analytic recipe at a smaller size to refine the
curved geometry. Geometry checks and response tolerance do not certify peak stress.

## Experimental beam bending benchmark

Use **Beam benchmark** in the desktop header, or:

```powershell
& .\.venv\Scripts\python.exe -m anvil beam-reference .\examples\beam-cantilever.json
& .\.venv\Scripts\python.exe -m anvil export-mystran-beam .\examples\beam-cantilever.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil check-mystran-beam .\examples\beam-cantilever.json --output .\runs
```

`beam-reference` computes closed-form values only. `export-mystran-beam` writes
an input deck without executing a solver. `check-mystran-beam` explicitly runs
MYSTRAN 19.0.0 and compares every nodal displacement/rotation and SPC reaction
against the reference, plus force/moment balance and external work. It requires
`ANVIL_MYSTRAN_EXECUTABLE` or `--executable`. Retained `beam-check.json` and raw
outputs describe success/failure. These folders have a dedicated beam reader: **Beam benchmark → Open beam run**
or `inspect-beam-run`. The main **Open run** remains for membrane results.

The model is a straight, origin-clamped, rectangular beam with tip loads in its
XY plane. `shear_factor=0` selects Euler–Bernoulli; a positive value (commonly 5/6
for the supplied rectangular shear-flexible benchmark) enables transverse shear
flexibility. No torsion, general frames, buckling or native beam stress recovery
is exposed. See [013](docs/ANVIL_013.md) for reference formulas and acceptance.

## Reopen and share a saved beam run

In **Beam benchmark**, select **Open beam run** and choose a passing `beam-export-*`
check folder or a portable `beam-run-*` folder. Review the Summary, Native nodal
values and Beam view tabs. The view joins saved native grid displacements with
straight segments and overlays reference grid values; its deformation scale is
explicit. Inputs changed after loading clear the review. **Save portable run**
copies the retained audit into a unique folder; **Export node CSV** writes all
six displacement/rotation and reaction components outside the source archive.

```powershell
& .\.venv\Scripts\python.exe -m anvil inspect-beam-run "C:\path\to\beam-run-folder"
& .\.venv\Scripts\python.exe -m anvil copy-beam-run "C:\path\to\beam-run-folder" --output .\shared-runs
& .\.venv\Scripts\python.exe -m anvil export-beam-csv "C:\path\to\beam-run-folder" --output .\beam-nodes.csv
```

Reopening requires no configured MYSTRAN executable or SolidsPy installation.
The reader verifies every listed file, cross-checks native JSON against the
retained F06, and recomputes the recipe/reference/nodal checks. Failed or export-only
folders cannot be promoted to review runs. Checksums establish integrity, not
cryptographic authorship. CSV exports contain native nodal values, not stresses.

## Checked time-resolution evidence reports

Export a replay-checked study with `anvil export-forced-time-report STUDY --output evidence.md`,
or use **Export checked Markdown report** in the desktop time-resolution study.
See [036C](docs/ANVIL_036C.md) for identity checks, pair details and numerical limits.
### Joint mode/time sensitivity

See [native joint sensitivity](docs/forced-joint-study.md) for the bounded nine-run mode-count x time-refinement study, checked summary/CSV, and eighteen-run native execution qualification. Passing sensitivity is local to the final four-edge corner, not mesh convergence or physical validation.

## ANVIL 040 harmonic workflow

[040](docs/ANVIL_040.md) adds portable, replay-checked harmonic reconstruction
archives, CLI request/schema/inspection and displacement/velocity/acceleration
phasor CSV export on the existing 037A modal kernel. This is analytical modal
reconstruction from native eigen evidence, not a native harmonic solver.


## ANVIL 043-044 harmonic postprocessing

[043 exact cycle envelopes](docs/ANVIL_043_HARMONIC_ENVELOPES.md) adds pointwise
peak/minimum/RMS vector magnitudes and local peak phases. These fields are not
a simultaneous deformation state.
[044 portable cycle animation](docs/ANVIL_044_HARMONIC_ANIMATION.md) exports one
physical-time period as a relative-path ParaView PVD/VTU collection. Both replay
checked eigen evidence and retain the analytical reconstruction limitations.

## Explicit resonance sampling (045)

See [bounded resonance-window refinement](docs/ANVIL_045_RESONANCE_REFINEMENT.md) for retaining baseline evidence while testing an explicitly refined frequency grid with unchanged local sensitivity gates.

## ANVIL 046: harmonic archive review

Replay harmonic archives, inspect sampled response, recompute local sensitivity
and export checked animation cycles from **File > Harmonic archive review**.
[Workflow and limitations](docs/ANVIL_046_HARMONIC_REVIEW.md).

## 047 native protocol gate

The real paired preCICE 3.4.0 benchmark passed on Ubuntu 24.04/WSL on 2026-11-10.
See [native protocol qualification](docs/ANVIL_047_PRECICE_QUALIFICATION.md).
This supersedes the previous host-interface blocker for this tested runtime only;
actual CFD/FE coupled participants remain unqualified.

## 048 optional FEniCSx conduction

ANVIL can execute existing 2D steady `ThermalCase` requests using real FEniCSx
0.11.0 in a separate qualified Python runtime, with independent equation checks
and solver-free archive reopening. See [FEniCSx conduction](docs/ANVIL_048_FENICS_CONDUCTION.md).
This bounded CLI/API integration is not a general multiphysics or CFD/FE coupling claim.

## 049 real thermal coupling reference

The [FEniCSx/preCICE thermal pair](docs/ANVIL_049_FENICS_PRECICE_PAIR.md) runs two
actual finite-element PDE participants through implicit native coupling. Native
field/flux/continuity and rollback checks pass. Its bounded 1D steady thermal
scope does not qualify CFD/structural aeroelastic FSI or general nonmatching meshes.

## ANVIL 050: native MOOSE conduction

Run and replay a bounded real MOOSE 1D steady conduction model from the CLI/API,
including heat generation, prescribed end temperatures and heat-balance checks.
The persistent Windows launcher uses an isolated WSL runtime.
[Scope, installation, commands and qualification](docs/ANVIL_050_MOOSE_CONDUCTION.md).
## 051 native Kratos structure

The [Kratos plane-stress backend](docs/ANVIL_051_KRATOS_STRUCTURE.md) runs real
native Windows TRI3 solves through the normal CLI and host API, with independent
mechanics checks and portable result archives. Qualified scope is linear 2D
plane stress, not general Kratos multiphysics or CFD/FSI.

This product includes Kratos Multi-Physics technology.
This product includes Kratos Structural Mechanics technology.

## 052 complete host regression evidence

[Run and interpret the complete host regression](docs/ANVIL_052_HOST_REGRESSION.md)
with explicit dependency preflight, source hashes, JUnit counts and skip reasons.
This closes the repeatability gap between isolated solver acceptance and the
host suite without treating unrun native/desktop tests as passed.

## ANVIL 053: native MOOSE mesh refinement

Quantify temperature and heat-flux field errors across native MOOSE meshes, with
observed convergence rates and solver-free replay. Exact nodal temperatures alone
do not establish field accuracy.
[Scope and commands](docs/ANVIL_053_MOOSE_MESH_STUDY.md).


### Native Kratos desktop solver (054)

The 2D desktop Solver menu now includes `kratos`. Select its separate Python
interpreter, then use Solve or Run mesh study for plate or mesh-project cases.
See [Kratos desktop integration](docs/ANVIL_054_KRATOS_DESKTOP.md) for runtime
selection, validation, and limits.
