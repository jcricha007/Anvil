# Integration review

Source: [Open Source Repos of Interest](https://drive.google.com/file/d/1YPWQrNm2EGk70CZ18zIBrT41oEyvDv9b9PmqM-jGXSw),
read on 2026-10-16 UTC. This review selects the 17 rows categorized **FEA** or
**CFD 2 FEA**. Aircraft, engine, control, CFD, CAD, and general software rows are
outside this first structural milestone; they have not been silently added as
dependencies. The complete selected inventory is packaged in
`anvil/data/integrations.json`, alongside direct Gmsh, PyCCX, CalculiX, PyVista and VTK entries outside the original
spreadsheet (24 entries total), and shown by `anvil integrations --json`.

For the full use/hold/defer breakdown, including all 36 spreadsheet entries,
see [repository decisions](REPOSITORY_DECISIONS.md). That decision record
incorporates the license-file and README findings described below.

## Selection

**SolidsPy** supplies the first real FE backend. Its small 2D elasticity API and
MIT license make it a practical starting point for validating the application
contracts. Version **1.1.0.post1** is pinned and exercised in the acceptance suite.
Installing ANVIL alone does not install it; use the `solidspy` extra.

**MYSTRAN** has an original membrane input exporter, native comparison commands,
and a registered 009 plane-stress TRI3 backend. The 007 nodal checks and four
008 native element benchmarks plus the L-bracket comparison passed on Windows.
009 five native direct-solve benchmarks and desktop solve/export/reopen passed
on Windows. 010 selected-solver mesh study acceptance was confirmed by the user before merge.
011 adds original solver-independent component inspection; no new solver repo is integrated.
The executable is installed separately; inventory never executes or probes it.
`available=false` with `availability_state=not_probed` records this absence of a
probe, rather than declaring that the configured binary is unusable. **Elmer** now has an experimental 015 thermal/structural adapter targeting 26.2,
with all ten 015 Windows native batch checks confirmed passed. **preCICE** and its participant adapters
are a later coupling layer for CFD-to-structure exchange; they are not substitutes
for an FE solver. These are architectural choices for the roadmap, not completed
integrations or proof that every repository will eventually be needed.

## Candidate matrix

| Spreadsheet repository | Role | Current status | Observed license / qualification |
| --- | --- | --- | --- |
| [SolidsPy](https://github.com/AppliedMechanics-EAFIT/SolidsPy) | 2D linear elasticity | Implemented, optional | MIT; pinned 1.1.0.post1 |
| [MYSTRANSolver](https://github.com/MystranSolver/MYSTRANSolver) | General structural backend | Registered native TRI3 backend and studies; 009 Windows acceptance passed; 010 Windows study acceptance confirmed | MIT metadata |
| [Elmer FEM](https://github.com/ElmerCSC/elmerfem) | Thermal/structural multiphysics | 015 adapter implemented; Windows native batch passed | Mixed/component licenses; metadata NOASSERTION |
| [preCICE](https://github.com/precice/precice) | Partitioned coupling | Planned | LGPL-3.0 metadata |
| [Python bindings](https://github.com/precice/python-bindings) | Coupling API | Planned | LGPL-3.0 metadata |
| [SU2 adapter](https://github.com/precice/su2-adapter) | CFD participant | Planned | LGPL-3.0 metadata; compatibility review required |
| [OpenFOAM adapter](https://github.com/precice/openfoam-adapter) | CFD participant | Planned | GPL-3.0 metadata |
| [CalculiX adapter](https://github.com/precice/calculix-adapter) | Structural participant | Planned | GPL-3.0 metadata; requires separate CalculiX |
| [EOF-Library](https://github.com/jvencels/EOF-Library) | Elmer/OpenFOAM coupling alternative | Deferred alternative | GPL-3.0 metadata |
| [MOOSE](https://github.com/idaholab/moose) | Multiphysics framework | Deferred | LGPL-2.1 metadata; separate native stack |
| [xara](https://github.com/peer-open-source/xara) | Nonlinear structural analysis | Deferred | BSD-2-Clause metadata |
| [BriefFiniteElement.Net](https://github.com/BriefFiniteElementNet/BriefFiniteElement.Net) | .NET FE backend | Deferred | LGPL-3.0 metadata |
| [FEALPy](https://github.com/weihuayi/fealpy) | Extensible FE research framework | Hold | COPYRIGHT.txt: GPL v3-or-later plus a commercial-inclusion restriction; clarification needed |
| [OpenRadioss fork](https://github.com/gabrielrussell/OpenRadioss) | Explicit dynamics | Deferred | AGPL-3.0 metadata; supplied fork is archived |
| [NASTRAN-93](https://github.com/nasa/NASTRAN-93) | Legacy solver/reference | Deferred | README identifies NASA Open Source Agreement 1.3; full agreement not audited |
| [External grid generators](https://github.com/precise-simulation/external-grid-generators) | Meshing wrappers | Deferred | Compiled Gmsh/Triangle bundle and MATLAB-oriented installer; not selected |
| [FEATool Multiphysics](https://github.com/precise-simulation/featool-multiphysics) | Multiphysics reference | Restricted; not integrated | Custom restrictive license, not an open-source dependency |

The license column records GitHub metadata observed on 2026-10-16, except for
SolidsPy, FEATool and FEALPy, whose license/copyright files were also read,
and NASTRAN-93, whose README identifies its agreement. Metadata is not a
complete component/transitive-dependency audit. Preserve license/version records
when any additional integration is implemented. Do not assume that using a
subprocess removes distribution obligations.

The FEATool license restricts modification and redistribution and limits its
free/trial use. ANVIL neither copies it nor treats it as a freely reusable
component. The spreadsheet's exact archived OpenRadioss fork is retained in the
inventory; a move to another upstream would be a separate, explicit decision.

## Primary implementation references

- [SolidsPy source/API](https://github.com/AppliedMechanics-EAFIT/SolidsPy/tree/master/solidspy)
- [SolidsPy release package](https://pypi.org/project/solidspy/1.1.0.post1/)
- [SolidsPy license](https://github.com/AppliedMechanics-EAFIT/SolidsPy/blob/master/LICENSE)
- [FEATool license](https://github.com/precise-simulation/featool-multiphysics/blob/master/LICENSE)

No upstream source trees or native executables are vendored. Implemented
third-party code is installed as a separate dependency; original application
code remains under the repository's existing license.

## Direct Gmsh integration (012; outside the spreadsheet)

Gmsh 4.15.2 is an optional pinned dependency (`.[gmsh]`) for two SI geometry recipes.
The Python API runs in a separate bounded worker, disables user configuration,
and writes physical groups and first-order MSH 2.2 ASCII. ANVIL validates the
imported mesh, recipe boundary coordinates/radii and area before loading it.
Inventory checks package metadata only; it does not load the native library.
Native Linux end-to-end tests pass; user reported PR147 merged; native Windows geometry acceptance is not separately recorded.
This does not integrate the external-grid-generators bundle. Elmer was integrated in 015 and passed its Windows native batch.
016 adds CalculiX 3D solids; preCICE and participant adapters remain later work.

Primary references: [Gmsh manual and API](https://gmsh.info/doc/texinfo/gmsh.html),
[upstream source](https://gitlab.onelab.info/gmsh/gmsh),
[release package](https://pypi.org/project/gmsh/4.15.2/).

## MYSTRAN bending benchmark (013)

Adds an experimental CBAR/PBAR straight cantilever workflow, with rectangular
section properties and separate beam schema. Native nodal displacement/rotation
and reaction checks use Euler–Bernoulli or shear-flexible closed forms. Unit tests
independently assemble the traditional two-node frame stiffness matrix. Native
Windows beam acceptance is pending; no general frame/shell solver or native beam
stress recovery is claimed. This extends the existing MYSTRAN integration and
adds no third-party runtime dependency. pyNastran 1.4.1 was used in a separate
development environment to parse/cross-reference generated decks; it is not an
application dependency or an integrated backend.

## Saved beam review (014)

013 / PR149 is merged as reported by the user. 014 adds original application
code to reopen a passing native beam-check folder without solver execution,
verify its hashes and F06/nodal correspondence, reproduce reference checks,
copy a portable audit and export raw six-DOF node CSV. The desktop shows native
nodal tables and clearly labelled deformed grid polylines. No new third-party
repository or native output format is added. Native beam force/stress recovery
is the next structural increment; Elmer and coupling remain later integrations.

## 015 batch status

The [015 batch](ANVIL_015_BATCH.md) extends MYSTRAN with native beam sections,
planar frames and flat bending shells, and adds separately installed ElmerSolver
26.2 steady thermal/plane-stress expansion. Source-format and traditional FEM
unit tests are distinct from native acceptance. preCICE, bindings and participant
adapters remain planned; one-way pressure/temperature exchange is original ANVIL
code. There is no CFD solver or coupled participant hidden in the transfer API.

## Direct 3D integrations (016; outside the spreadsheet)

[ANVIL 016](ANVIL_016_3D_SOLIDS.md) adds PyCCX 0.2.0 (BSD-2-Clause), separately
installed CalculiX 2.23 (GPL-2.0), PyVista 0.49.1 (MIT) and VTK 9.7.1
(BSD-3-Clause). Gmsh 4.15.2 now also generates quadratic volume meshes from
box/cylinder/STEP geometry. Linux native tension/pressure/cantilever mesh
benchmarks and curved-cylinder solves passed; Windows acceptance is required.
PyCCX's TET10 map and 3D stress-invariant issue are handled explicitly in the
ANVIL adapter. This does not integrate the preCICE CalculiX adapter, which has
separate compatibility requirements. No other spreadsheet candidate changes
status because of this 3D addition.

## 017 embedded desktop / coupling foundation

PyVistaQt and Qt for Python are additional direct UI integrations outside the
spreadsheet. The inventory now contains 24 entries. preCICE core/bindings are
marked **experimental**, distinguishing implemented protocol/runtime code from
completed paired native acceptance. Real 3.4.0 core/binding loading and config
validation pass; native socket transport is blocked in the development host.
No SU2/OpenFOAM/CalculiX participant adapter is promoted by this change. See
[017](ANVIL_017_WORKBENCH.md) for the exact scope, pinned optional packages,
Windows desktop acceptance commands and outstanding coupling gate.


018 adds direct qualified meshio 3.0.0 MSH reading (the SolidsPy-compatible
version) and Trimesh 5.1.1 surface inspection. VTU uses existing PyVista/VTK's
native reader. Original ANVIL code preserves the bounded INP subset, named sets,
source IDs, SI conversions, typed exchanges and schematic validation. Optional
pywin32 311 enables an experimental installed-SolidWorks bridge; this does not
make SolidWorks/nTop open-source dependencies. The experimental bridge accepts
SLDPRT/SLDASM for STEP body inspection/selection. A separate experimental nTop
Automate adapter executes prepared export notebooks through an installed licensed
runtime; it does not parse implicit geometry. Closed single surface shells can
be volume meshed with Gmsh's discrete reconstruction and bundled Netgen
optimizer. This is not a separately integrated Netgen mesher or a new solver.
