# ANVIL build pathway and integration status

For the current standalone sequence after milestone Y, see the [build plan](BUILD_PLAN.md) and [capability audit](CAPABILITY_AUDIT_2026-12-30.md).

This page preserves the historical [ANVIL 025](ANVIL_025_BONDED_ASSEMBLIES.md)
build sequence. It is not the current release record. See
[`pyproject.toml`](../pyproject.toml) for the package version and the milestone
notes in this directory for feature availability and acceptance evidence.
For shared-host work already merged, see the [project reference reader](https://github.com/Project-Oxcart/Project-Oxcart/pull/511)
and [editor lifecycle cleanup](https://github.com/Project-Oxcart/Project-Oxcart/pull/532).
The [2026-10-28 capability audit and roadmap](ROADMAP_2026-10-28.md) supersedes
the older forward-looking sequence below. The starred-repository review (`STARRED_REPOSITORIES_2026-10-28.md` in OXCART)
updates the source recommendations; no new runtime dependency is added in 025.
The [USD BRep assessment](USD_BREP_ASSESSMENT.md) defines a conditional CAD
exchange experiment after the nonlinear verification work.
This is the
standalone structural application's roadmap; other Oxcart applications have
separate integrations. Spreadsheet decisions remain in
[REPOSITORY_DECISIONS.md](REPOSITORY_DECISIONS.md).

| Repository | Integrated contribution | Acceptance status |
| --- | --- | --- |
| SolidsPy 1.1.0.post1 | Default linear plane-stress TRI3 solver and studies | Existing mathematical/native-library tests |
| MYSTRANSolver 19.0.0 | Native membrane backend/studies; beam benchmarks/review; 015 section recovery, general planar frames, flat bending shells, frame thermal loads | Windows acceptance passed, including all 015 native batch cases |
| Elmer FEM 26.2 | 015 native steady conduction and sequential plane-stress thermal expansion, VTU review | All 015 Windows native heat, expansion and temperature-transfer checks passed |
| Direct Gmsh 4.15.2 (outside sheet) | Plate-hole / filleted bracket TRI3 meshes; 016 box/cylinder/STEP C3D10 volume meshes | Linux native geometry acceptance; other platforms separately accepted |
| PyCCX 0.2.0 (outside sheet) | Set/result deck helpers and FRD/DAT parsing for 3D | Native Linux output/benchmark qualification; corrections documented in 016 |
| CalculiX 2.23 (outside sheet) | Native linear static quadratic 3D solids | Linux tension, pressure, bending/refinement and curved-solid checks passed; Windows 016/017 acceptance passed; 018 formats have a separate gate |
| PyVista 0.49.1 / VTK 9.7.1 (outside sheet) | 3D visualization, sections, clipping, probing and VTU | VTU roundtrip and Linux offscreen rendering exercised; Windows 017 graphics acceptance passed |
| PyVistaQt 0.13.1 / Qt for Python Essentials 6.10.2 | Embedded 3D UI | Linux Qt/VTK/native solve workflows exercised; Windows 017 desktop acceptance passed |
| preCICE core / bindings 3.4.0 | Experimental protocol foundation | Native loading/config validation passed; paired acceptance blocked by host interface discovery |

NumPy, SciPy, Pydantic, Matplotlib and Tk support the application. ANVIL's data
contracts, UI/CLI, region compilation, refinement, physical checks, interchange,
conservative pressure transfer and temperature interpolation are original code.
No additional solver is implied by a new original-code module.

## Build sequence

1. **Foundation, inspection and geometry: shipped through 012.** Standalone
   desktop/headless interfaces, SolidsPy/MYSTRAN membranes, named meshes and
   physical assignments, studies, portable audit/review, component probing, Gmsh.
2. **Beam review: shipped through 014.** Typed cantilever, native displacement/
   rotation/reaction benchmarks, solver-free review and portable CSV/plots.
3. **PreCICE prerequisite batch: shipped in 015; full Windows native acceptance passed.**
   Beam section forces/stresses; general planar frames and flat bending shells;
   Elmer steady heat/thermal expansion; conservative one-way pressure resultants
   and verified temperature interpolation; desktop/CLI/API; single native batch
   gate. See the batch's explicit physical/numerical limits.
4. **3D solids: implemented in 016.** PyCCX / CalculiX C3D10 linear statics,
   Gmsh primitive/STEP volume meshes, physical verification, PyVista/VTK review
   and portable exports. See 016's explicit limits and Windows acceptance gate.
5. **017: embedded 3D desktop and experimental preCICE foundation.** Qt/PyVista
   face selection, assignments, solving and results in one workbench. Native
   core/bindings 3.4.0 load and configuration validation pass; bounded protocol
   reference and lifecycle/supervisor checks are implemented. Full paired native
   acceptance is pending a host that permits socket interface discovery.
6. **018: CAD and mesh interoperability.** STEP/IGES/BREP inspection and
   selected-body meshing; qualified INP/MSH/VTU mesh interchange; STL/OBJ/PLY/3MF
   inspection; optional experimental SolidWorks part bridge; checksummed exchange
   records and a typed schematic definition. Native NTOP parsing is not implemented.
7. **Deferred: shared project workflows and analysis providers.** Host schematic UI,
   artifact registry, parameter propagation and update scheduling across Whisper,
   ANVIL and a future vibration/other-analysis participant. Unloaded modal and
   linear buckling shipped in 019, nonlinear statics in 020, archive review in
   021, and nonlinear desktop authoring/execution in 022. 3D heat/expansion and
   multiple-material/connection cases still need their own contracts and native gates.
8. **Qualify coupled participants.** Pass the paired preCICE protocol gate and
   choose compatible actual participants, lifecycle, rollback, interface mapping
   and a reproducible two-way benchmark. SU2 is conditional on Whisper's runtime;
   OpenFOAM is an alternative. The CalculiX participant needs separate compatibility
   qualification and does not adapt MYSTRAN.
9. **Later capabilities and distribution.** Platform acceptance, installers/notices,
   3D frames/curved shells, assemblies, contact, nonlinear/transient response and
   dynamics need explicit contracts and validation.

MOOSE, xara, OpenRadioss, NASTRAN-93, BriefFiniteElement.Net and EOF-Library remain
deferred alternatives. External grid generators were not selected. FEATool is
restricted and FEALPy remains on hold pending license clarification; no code was
copied from either. Full spreadsheet use/hold/defer decisions remain recorded.

## Code skeleton

| Boundary | Modules | Host responsibility |
| --- | --- | --- |
| Membrane geometry / cases | `models`, `mesh`, `regions`, `geometry`, `refinement` | Versioned SI requests, physical assignments |
| Membrane services / studies | `service`, `backends`, `studies`, `project_studies` | Backend selection, progress/cancellation, preservation |
| Beam recovery / review | `beams`, `mystran_beams`, `beam_elements`, `beam_archives` | Recipe, native checks, signed local sections, CSV |
| General structure | `structural`, `structural_results`, `engineering_examples` | Planar frame/flat-shell contracts, native decks, original physical checks |
| Heat / expansion | `thermal` | Elmer mesh/SIF, bounded native execution, VTU binding/recovery |
| One-way exchange | `transfer` | Explicit SI frames, pressure force/moment audit, verified Kelvin interpolation |
| Audited native interchange | `mystran_native`, `engineering_runs` | Version pinning, time/file limits, native provenance and solver-free copies/review |
| 3D solids | `solids`, `solid_meshing`, `calculix`, `solid_results`, `solid_archives`, `solid_studies` | SI C3D10 inputs, native solve, original checks and portable review |
| Embedded 3D UI | `solid_qt_ui`, `solid_scene`, `solid_desktop`, `solid_jobs` | Optional Qt event loop, true face-ID selection and main-thread rendering |
| Coupling foundation (experimental) | `coupling`, `coupling_participant`, `coupling_cli` | External native Python, version/readiness checks, bounded protocol reference; full pair acceptance pending |
| 3D visualization | `solid_viewer` | Optional process-isolated PyVista/VTK and VTU export |
| Interaction | `gui`, `beam_ui`, `engineering_ui`, `cli`, `engineering_cli`, `solid_ui`, `solid_cli` | Desktop and CLI share the host-facing services |
| Batch gate | `acceptance` | Native beam/frame/shell/heat/expansion/transfer benchmarks; missing runtimes explicit |

A larger host can import these APIs without Tk or solver discovery at import.
The standalone application remains independently installable. New native scope
must pass its native gate before promotion from experimental capability.


## Oxcart Workbench direction

The user's goal is a Workbench-style project connecting Whisper, ANVIL and a
future vibration/other-analysis participant, while each application stays
standalone. 018 implements reusable exchanges and validates a schematic schema;
it does not add a shared host GUI or execute other applications.

| Stage | Deliverable | State |
| --- | --- | --- |
| 016–017 | Native 3D solids and embedded Qt/PyVista workbench | Windows user acceptance passed before merge |
| 018 | CAD inspection/body selection, IGES/BREP, FE INP/MSH/VTU, surface previews/closed-shell volume meshing, typed hashed exchanges | Implemented; Windows new-format gate pending |
| 018 optional | Read-only SLDPRT/SLDASM → STEP and prepared NTOP → CAD/FE/surface export | Experimental; real SolidWorks part/assembly and licensed nTop notebook gates pending |
| Shared project host | Schematic UI, artifact registry, parameter propagation and update scheduling | Planned |
| Analysis providers | Modal/buckling, 3D heat/expansion, multiple materials/connections and response analysis | Planned; each needs native mathematical benchmarks |
| Multiphysics project | Verified mappings and qualified preCICE participant pair connecting actual apps | Experimental foundation only; native paired qualification pending |

Meshio 3.0.0 is explicitly used for qualified MSH reading to preserve compatibility
with SolidsPy's exact dependency. VTU uses native VTK to support compressed/raw
files. Trimesh 5.1.1 handles surfaces; lxml 6.0.2 and NetworkX 3.5 support 3MF.
Pywin32 311 is an optional experimental Windows dependency; SolidWorks and nTop
remain separately licensed authoring tools. nTop enters through STEP/FE INP or
an experimental prepared-notebook export adapter; native acceptance is pending.

`cad_import`, `mesh_interchange`, `surface_meshing`, `ntop_bridge`, `interchange` and `workflow` are the new service
boundaries. `ExchangeArtifact` carries payload and upstream hashes;
`WorkflowProject` validates acyclic typed ports. Runtime execution and physical
quantity/coordinate-frame validation must be added by the future host and solver
adapters. Shared geometry can feed separate fluid and structural discretizations.

## Current fidelity priority

019 adds native constrained modal and linear buckling analyses with sparse matrix audits, beam-limit/refinement/scaling qualification, normalized shape review and immutable exports. 020–022 add bounded nonlinear statics and the desktop workflow; 023 adds spatial results and 024 adds native mesh/load-increment studies for generated presets. Next work is multi-body/material/connection foundations, 3D thermal and deeper modal qualification; see the current roadmap for dependencies and acceptance gates. Broader CAD refinement and local mesh-quality controls remain open. Whisper/shared-host work remains deferred while ANVIL matures independently.
