# Architecture and development roadmap

Current scope and sequencing: [2026-10-28 roadmap](ROADMAP_2026-10-28.md).
Historical milestone sections below describe their original contracts.
`nonlinear_ui.py` now authors the same `SolidNonlinearRequest` used by the CLI;
`solid_jobs.py` executes and verifies it outside the Qt event loop. The 021
review dialog remains an archive snapshot, separate from the editable mesh.
023 adds `nonlinear_scene.py` for quadratic display geometry and physical IP
samples, `nonlinear_history_ui.py` for Qt-only plots, and a lazily constructed
`nonlinear_spatial_ui.py` viewer. All use the same checked `NonlinearReview`.
Visual scale affects coordinates only. Exports still reopen and verify the
archive, and summaries/history remain usable without importing VTK.

024 adds `nonlinear_studies.py` for bounded requests, a physical end monitor and
two independent refinement series. `nonlinear_study_archives.py` checks the
complete nested inventory, rebuilds every expected mesh/case/control request,
replays native children and recomputes all comparisons. A cached scalar sample
avoids retaining every child's field arrays. `nonlinear_study_ui.py` is Qt-only;
child spatial review uses the existing nonlinear dialog on request. Background
jobs and CLI share these services. A completed study can miss its tolerance and
still be reviewed; failed/cancelled studies retain diagnostics only.

025 adds `assemblies.py` for explicit element/body/material ownership and matching
shared-node bonds. `assembly_meshing.py` prepares fragmented serial bars in an
isolated Gmsh process. The existing static runner/parser and archive verification
are parameterized for the assembly contract; `assembly_results.py` supplies each
element's material and recovers per-body interface forces from native IP stress.
`assembly_review.py` owns the checked snapshot; the Qt tables and optional spatial
viewer share it. Exports reverify against that snapshot. Nodal stress is excluded
from assembly results because averaging would cross material boundaries.

## Boundaries

| Layer | Owns | Integration rule |
| --- | --- | --- |
| `models.py` | Versioned SI input/result contracts and mesh/support validation | No GUI or solver imports |
| `mesh.py` / `gmsh_import.py` | SI mesh/region contracts, topology checks, bounded source import | No GUI or solver dependency |
| `regions.py` | Mesh projects and consistent named-condition compilation | Produces an unchanged schema 1.0 solver case |
| `mesh_ui.py` | Desktop mesh project editor | Calls the same import/compiler API used by hosts |
| `cases.py` | Original rectangular meshes and load/support presets | Produces ordinary `AnalysisCase` data |
| `service.py` | Shared `solve_case` entry point and backend selection/injection | Revalidates mutable cases before execution |
| `backends/` | Translation to upstream APIs and recovery of verified result data | Optional dependencies imported only for a solve |
| `archives.py` | Manifest-verified typed single-run restoration | Imports no solver, Tk or Matplotlib |
| `documents.py` | Mesh/project file routing for desktop loading | Strict validation; never drops project conditions on fallback |
| `mystran_elements.py` | Native TRI3 fiber parsing, tensor rotation and physical checks | No solve; passing experimental fields can use the existing run/view contract |
| `mystran_native.py` | Experimental isolated native execution and nodal comparison artifacts | Version-gated F06/PCH subset; native solves use physical checks, comparison commands additionally run SolidsPy |
| `mystran.py` | Audited, deterministic input deck export for the existing XY membrane contract | No native solver, GUI or process dependency; never returns an analysis result |
| `io.py` | Case JSON and portable run records/CSV/checksums | Requires result/input digest match |
| `reporting.py` | Displacement components and raw/outside-support-band stress summaries | Preserves raw results and records the physical filter distance |
| `refinement.py` | Conforming uniform subdivision and parent/child lineage | Preserves edge regions; node regions retain original points |
| `project_studies.py` | Imported-project refinement, monitoring and bounded study execution | Recompiles named physical assignments for every mesh |
| `studies.py` | Generated-plate recipes, refinement, monitored response, and stop reasons | Uses the same solver service and preserves loads/supports |
| `inspection.py` | Solver-free element probes and deterministic reference/deformed hit testing | Reads native global XY fields; no solver or GUI imports |
| `plotting.py` | Matplotlib mesh/results view | No Tk dependency |
| `gui.py` / `cli.py` | Standalone interaction | Calls the same service used by a future host |
| `data/integrations.json` | Reviewed source inventory and capability status | Candidate entries do not become executable adapters |

ANVIL is a separate Python distribution in this monorepo. Do not import aircraft
workflow modules into the core. Oxcart can later depend on the ANVIL package,
pass versioned case data, and consume results. Keep large external native
solvers in separate processes/environments where practical; exchange explicit
case/run files instead of depending on a desktop application's state.

## First solver contract

- Analysis: static, small-displacement, isotropic linear elastic plane stress.
- Mesh: straight-sided, counterclockwise three-node triangles; node IDs are
  zero-based input list indices. No coincident/unused nodes or duplicate triangles.
- Uniform thickness and one material per case; SI quantities are explicit in field names.
- Supports: ux/uy fixed to zero. Each connected component must remove the three
  planar rigid-body modes; this is necessary but not sufficient for numerical stability.
- Loads: physical nodal forces in N. Duplicate entries are summed, including at supports.
- Results: nodal displacement and reactions; constant element strain and stress
  in `(xx, yy, xy)` order. Strain xy is engineering shear; stress xy is shear stress.
- Von Mises: plane-stress expression `sqrt(sxx² - sxx*syy + syy² + 3*txy²)`.
- No mass, dynamics, eigenvalue, or plane-strain result is claimed.

The SolidsPy adapter uses upstream `assemutil.DME`, `assemutil.assembler`,
`solutil.static_sol`, `femutil.elast_diff_2d`, and `femutil.umat` from the pinned
1.1.0.post1 release. Original code handles case translation, uniform thickness
scaling, force accumulation, zero-DOF elimination, reactions, equilibrium,
unsmoothed element recovery, and result packaging.

SolidsPy's 2D stiffness is per unit thickness. ANVIL multiplies it by thickness
in metres before applying physical forces. Coordinates are centered and uniformly
normalized for assembly to avoid the upstream absolute Jacobian tolerance at
small metre-scale meshes. In-plane unit-thickness stiffness is unchanged under
uniform coordinate scaling; strain operators are divided by the normalization
length when recovering physical strains. Tests verify this and thickness scaling.

Numerical acceptance requires finite fields, relative free-DOF residual <=1e-7,
and global force and moment balance <=1e-7. Force norms use the sum/norm of
individual nodal forces, so self-equilibrated loads do not produce a zero
denominator. Model-scale displacement above 5% of the span adds a warning;
that heuristic is not a nonlinear validity proof.

## Portability and provenance

Input and result JSON each carry schema version 1.0. Reject unknown fields,
units, and unsupported analysis types instead of silently converting or dropping
them. Future formats require an explicit schema migration.

A run contains `case.json`, `result.json`, `nodes.csv`, `elements.csv`, and
`summary.json`, and `manifest.json`. Results identify the normalized case SHA-256 and backend version;
the manifest hashes each payload. They form the future interchange boundary
for a larger application. No source spreadsheet content is sent to a solver.

ANVIL 002 retains those case/result contracts and introduces separate schema 1.0
study and result-summary documents. See [ANVIL_002.md](ANVIL_002.md) for the
successive-mesh criterion, support-band definition, archive layout, and validation.

ANVIL 003 introduces separate mesh/project schema 1.0 documents and a compiler
from named boundary conditions into the existing solver case. Run archives can
include a verified mesh project. See [ANVIL_003.md](ANVIL_003.md) for format limits,
load integration equations, selection semantics, and acceptance examples.

ANVIL 004 adds separate project-study and refinement-map schema 1.0 documents.
The full archive keeps the base source project and each derived project. See
[ANVIL_004.md](ANVIL_004.md) for node/edge semantics, mesh budgets and acceptance.

ANVIL 005 adds verified single-run restoration and portable desktop setup without
changing case/result schema 1.0. See [ANVIL_005.md](ANVIL_005.md) and
[macOS setup](MACOS_SETUP.md).

ANVIL 006 adds an input-only MYSTRAN export bridge without changing the solver
case or result contract. It is callable by a future host without opening the
desktop. See [ANVIL_006.md](ANVIL_006.md) for card semantics and native validation
still required. The export manifest is distinct from a solved-run manifest;
`read_run` does not treat an input deck as an analysis result.

ANVIL 007 adds experimental native process and F06/PCH nodal checks. The check archive
is separate from a solved-run archive; a passing per-case comparison does not
create a native `AnalysisResult`. Native element stress recovery and real Windows
acceptance remain prerequisites for enabling a MYSTRAN solve backend. See
[ANVIL_007.md](ANVIL_007.md).

ANVIL 008 adds native fiber element recovery behind `check_mystran(...,
include_elements=True)`. A fully passing check can archive an experimental
`AnalysisResult` through the existing run exporter for desktop review. Its four native Windows benchmarks and L-bracket element comparison passed
before 009 backend activation.
See [ANVIL_008.md](ANVIL_008.md).

ANVIL 009 registers `backends/mystran.py` with the shared solver service and adds
explicit desktop/CLI selection. The common native runner never calls SolidsPy in
solve mode; comparison mode still adds a reference. Native fields are checked
against the CST B operator, plane-stress D matrix, assembled internal forces and
external work, without assembling or solving an ANVIL stiffness matrix. Native
text precision controls the physical-check tolerances. Result archives retain
schema 1.0; a separate diagnostic folder preserves the deck, raw native output,
checks and hashes. Mesh studies remain explicitly SolidsPy-only. See [009](ANVIL_009.md).

ANVIL 010 extends backend selection to both mesh-study runners. `study_solver.py`
normalizes legacy request documents, selects the effective solver and enforces
per-level backend/version consistency. Study request/report schema 1.1 carries
solver provenance and optional solver-failure details; core case/result and
mesh/project contracts remain 1.0. CLI/desktop capture a solver selection once
for the job. Runtime executable paths/timeouts stay outside portable request JSON.
Solver failure retains verified completed levels and lineage; export validates
all provenance associations before creating any output directory. See [010](ANVIL_010.md).

ANVIL 011 adds `inspection.py`, six signed component contours and an Element
probe output panel. Point selection uses displayed triangle geometry while probe
geometry is reported in reference coordinates. Raw field values are read from
the existing result contract; engineering shear is never halved. `probe-run`
verifies a portable archive before returning a separate schema 1.0 probe record,
without solver/GUI execution. Existing case/result/study schemas are unchanged.
See [011](ANVIL_011.md) and the [build pathway](BUILD_PATHWAY.md).

## Development sequence

1. **0.1 — working standalone foundation:** plane stress adapter, common contracts,
   GUI/CLI, physical benchmarks, and portable run exports.
2. **Mesh and structural fidelity:** mesh interchange with named node/element sets,
   stable selection of load/support regions, a MYSTRAN deck writer/runner/parser,
   3D beam/shell/solid contracts, and independent benchmarks for each supported element.
3. **Thermal/structural:** Elmer backend, temperature/material data, thermal expansion,
   and validated thermal-stress problems. Preserve single-physics use.
4. **CFD load transfer:** an independent coupling service using preCICE and verified
   SU2/OpenFOAM/CalculiX participants. Start with one-way pressure loads, coordinate
   frames/units, conservative force/moment transfer, and a reproducible benchmark
   before attempting two-way FSI with Whisper.
5. **Advanced response:** assess xara, MOOSE, FEALPy, or OpenRadioss separately for
   nonlinear, multiphysics, or explicit dynamics requirements. Do not merge them
   all into one runtime or assume identical result semantics.

Each native backend needs explicit executable discovery, supported-version
checks, an isolated run directory, bounded process execution, captured diagnostics,
exit-status validation, result parsing, and acceptance tests with the actual tool.
Availability must remain separate from an implemented and validated capability.

## 015 native engineering boundary

`structural.py` and `thermal.py` define separate version 1.0 records; they do not
reinterpret the membrane `AnalysisCase` as a bending model. `engineering_runs.py`
provides bounded runs, source/deck associations and solver-free native-backed
review. `transfer.py` handles one-way pressure/temperature exchange, independent
of Tk and preCICE. `engineering_ui.py` and `engineering_cli.py` call these same
services; the separate window preserves the main workbench's three input tabs.
`acceptance.py` is the single native batch gate. See [015](ANVIL_015_BATCH.md) for
physical limits, provenance, installation and acceptance commands. Native scope
is experimental until actual runtimes pass; test-only matrix assemblies never
serve production solves.

## 016 three-dimensional boundary

`solids` defines distinct SI C3D10 records and element verification functions.
`solid_meshing` owns the isolated Gmsh process, STEP scaling and CAD provenance.
`calculix` uses actual PyCCX deck/result helpers and a bounded CalculiX 2.23
process; it never invokes an in-house FE solver. `solid_results` independently
checks native kinematics, constitutive response, equilibrium and work.
`solid_archives` reopens a checksummed run by binding its native deck/results
to the original request and recomputing the checks. `solid_studies` regenerates
geometry for displacement studies and the native benchmark batch. `solid_cli`
and `solid_ui` share these services. `solid_viewer` lazily imports PyVista/VTK
and runs in its own process when launched from Tk. Heavy optional packages and
solver discovery remain absent from `import anvil`.

## 017 embedded rendering and optional coupling runtime

`solid_scene` maps tessellated exterior quadratic faces to their actual element /
CalculiX face IDs. `solid_qt_ui` owns Qt/VTK rendering and interaction; background
`solid_jobs` capture only copied inputs and queues. `solid_desktop` launches the
Qt process from Tk without mixing event loops or eager native imports.
`coupling` supplies versioned reference requests, runtime probing, native paired
supervision and verified reference archives. `coupling_participant` is a standalone
script runnable by a separate Python installation with native preCICE bindings;
it imports neither ANVIL nor its GUI packages. The benchmark is algebraic protocol
qualification, not a replacement FE solver or production CFD participant. Runtime
loading and full socket transport qualification remain distinct.


## Shared workflow boundaries (018)

See [ANVIL 018](ANVIL_018_INTERCHANGE.md) for contracts and explicit limits.
Geometry is a normalized SI BREP artifact; a structural FE mesh is an ANVIL
C3D10 artifact. CAD readers, mesh readers, surface inspection/volume meshing,
native SolidWorks conversion and prepared nTop notebook execution run in bounded
worker processes. The two commercial-tool adapters are experimental pending
native acceptance; assembly export selects one body and does not add contact.
Desktop widgets only
collect requests and render returned records; they do not own file readers or
solver behavior. Existing analysis archives remain independent of the source CAD
application and imported mesh archives can be reopened without the authoring tool.

The versioned workflow schema is a host-facing schematic definition, not a new
solver or a claim of implemented cross-app execution. The future host must bind
app capabilities, versions, parameter changes and physical field adapters.
Bidirectional physics iterations belong in a validated coupling system rather
than weakening cycle checks in the static dependency graph.

## Eigenanalysis (019)

`solid_eigen` validates scope and owns bounded native jobs; `eigen_results` binds native DAT/FRD data and audits sparse exported matrices without a Python eigensolver. `eigen_archives` replays immutable runs and exports dimensionless shapes; `eigen_acceptance` qualifies beam limits, mesh refinement and scaling. CLI and `eigen_ui` use those services. [Supported scope and desktop gates](ANVIL_019_EIGENANALYSIS.md).
