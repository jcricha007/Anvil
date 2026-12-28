# Repository selection for ANVIL

For current decisions, see the 2026-10-28 audit of all 66 starred repositories (`STARRED_REPOSITORIES_2026-10-28.md` in OXCART).
The following is the historical spreadsheet review. Elmer and the bounded
preCICE foundation have since been implemented; modal/nonlinear capabilities
have expanded. xara's nested OpenSees terms need review before adoption.

Reviewed 2026-10-16 against the current [Open Source Repos of Interest spreadsheet](https://docs.google.com/spreadsheets/d/1YPWQrNm2EGk70CZ18zIBrT41oEyvDv9b9PmqM-jGXSw/edit).
The sheet has 36 repositories; 17 are labeled FEA or CFD 2 FEA. The decisions
below apply to ANVIL, not every project in Oxcart. SolidsPy is the default; 009 adds a registered MYSTRAN TRI3 backend following 008 Windows element acceptance.
Planned integrations remain subject to capability, version, license and physical
acceptance checks before implementation. A GitHub metadata label alone is not
a complete license review.

## Use now or plan as the main stack

| Repository | Decision | Intended contribution |
| --- | --- | --- |
| [SolidsPy](https://github.com/AppliedMechanics-EAFIT/SolidsPy) | Use now; optional pinned backend | Current 2D linear elastic plane stress solver; original ANVIL code owns the application, data contracts, load compilation, studies and exports. |
| [MYSTRANSolver](https://github.com/MystranSolver/MYSTRANSolver) | Use now; separately installed native TRI3 backend | Original writer, bounded runner and native global-XY field recovery support the current plane-stress contract. 008 native Windows element tests and L-bracket comparison passed; 009 five native Windows backend benchmarks and desktop solve/export/reopen passed. 010 native study/desktop acceptance was confirmed before merge. 011 adds original component inspection. No native code is bundled. Bending and 3D contracts remain planned. |
| [Elmer FEM](https://github.com/ElmerCSC/elmerfem) | Plan for thermal/structural work | Temperature fields, conduction and structural coupling. Review solver, libraries and GUI components separately before packaging. |
| [preCICE](https://github.com/precice/precice) | Plan for a later coupling service | Exchange fields between separate physics participants; does not replace an FE or CFD solver. |
| [preCICE Python bindings](https://github.com/precice/python-bindings) | Plan with preCICE | Python orchestration of the coupling interface. |
| [preCICE SU2 adapter](https://github.com/precice/su2-adapter) | Conditional plan | Use if the selected coupled CFD participant is SU2 and version compatibility is verified. |
| [preCICE OpenFOAM adapter](https://github.com/precice/openfoam-adapter) | Conditional alternative | Use for an OpenFOAM participant if that path is needed; both CFD adapters are not mandatory dependencies. |
| [preCICE CalculiX adapter](https://github.com/precice/calculix-adapter) | Conditional structural coupling path | Requires a separate compatible CalculiX installation. It does not automatically couple ANVIL's SolidsPy or MYSTRAN backends. |

This is the intended stack, not a promise to install every component. The current inspection upgrade uses original code without introducing another
dependency. See [build pathway](BUILD_PATHWAY.md) for the planned sequence.
Keeping solver adapters behind the public service supports both standalone ANVIL
and later integration into a larger Oxcart application.

## Cannot include under the reviewed terms, or hold pending clarification

| Repository | Decision | Specific reason |
| --- | --- | --- |
| [FEATool Multiphysics](https://github.com/precise-simulation/featool-multiphysics) | Do not copy, modify or bundle as an open-source component | Its [custom license](https://github.com/precise-simulation/featool-multiphysics/blob/master/LICENSE), particularly sections 2, 2.1 and 2.5, restricts derivative works and redistribution; its free/trial grant is limited to personal noncommercial evaluation. A separate arrangement would be needed for the proposed reusable integration. |
| [FEALPy](https://github.com/weihuayi/fealpy) | Hold before inclusion | [COPYRIGHT.txt](https://github.com/weihuayi/fealpy/blob/main/COPYRIGHT.txt) states GPL v3-or-later and also adds a commercial-inclusion/sale restriction. That combination needs clarification from the rights holder before selecting a release and distribution arrangement. Do not treat it as simply unlicensed or as a clear standard GPL grant. |

GPL/LGPL/AGPL labels do not by themselves mean a project cannot be used. They
bring different conditions depending on the specific code and distribution.
We have not performed a complete licensing audit of these future integrations.
Running a tool as a subprocess is an architectural boundary, not an automatic
exemption from distribution obligations.

## Do not select for the current ANVIL roadmap

These are scope/maintenance decisions, not blanket claims of legal prohibition.

| Repository | Current decision and reason |
| --- | --- |
| [EOF-Library](https://github.com/jvencels/EOF-Library) | Defer as an alternative Elmer/OpenFOAM coupling route. Start with one preCICE-oriented coupling architecture rather than maintaining parallel coupling systems. |
| [MOOSE](https://github.com/idaholab/moose) | Defer. A broad multiphysics framework adds a separate native framework, environment and model setup; reconsider if a concrete problem requires its physics. |
| [xara](https://github.com/peer-open-source/xara) | Defer until nonlinear structural requirements and benchmarks exist. The present supported problem is small-displacement linear elasticity. |
| [BriefFiniteElement.Net](https://github.com/BriefFiniteElementNet/BriefFiniteElement.Net) | Defer. Adds a .NET integration boundary and overlaps the planned structural backend. |
| [gabrielrussell/OpenRadioss](https://github.com/gabrielrussell/OpenRadioss) | Do not build on this exact archived copy now. Explicit dynamics is outside current scope. If it becomes a requirement, separately assess a maintained upstream, exact version and distribution terms. The archive state is a maintenance issue, not a license prohibition. |
| [NASA NASTRAN-93](https://github.com/nasa/NASTRAN-93) | Defer as a legacy reference. Its [README](https://github.com/nasa/NASTRAN-93/blob/master/README.md) identifies NASA Open Source Agreement 1.3, points to NASTRAN-95, and says technical support is unavailable. It is not accurate to conclude there is no license merely because metadata did not identify one. Prefer assessing MYSTRAN for the planned backend. |
| [external-grid-generators](https://github.com/precise-simulation/external-grid-generators) | Do not select this bundle. Its [README](https://github.com/precise-simulation/external-grid-generators/blob/master/README.md) describes compiled Gmsh/Triangle binaries and a MATLAB-oriented installer for FEATool. Review a direct upstream mesher separately when generation is needed. ANVIL's current Gmsh file import uses original reader code; it neither vendors nor executes this bundle. |

## Other 19 spreadsheet repositories

These are outside ANVIL's current dependency plan. A possible Oxcart owner is
shown for architectural context, not as an integration commitment or license
approval. Their licenses and APIs have not been audited in this structural review.

| Spreadsheet repositories | Potential owner / reason outside ANVIL |
| --- | --- |
| [MACH-Aero](https://github.com/mdolab/MACH-Aero), [Aviary](https://github.com/OpenMDAO/Aviary), [SUAVE](https://github.com/suavecode/SUAVE), [FAST-OAD](https://github.com/fast-aircraft-design/FAST-OAD), [ntop-suave](https://github.com/bradrothenberg/ntop-suave) | Aircraft design / optimization workflow. Exchange geometry, loads or results through defined interfaces if needed. |
| [LADAC](https://github.com/iff-gsc/LADAC), [rosplane](https://github.com/byu-magicc/rosplane), [Aircraft-Physics](https://github.com/gasgiant/Aircraft-Physics), [vision_to_mavros](https://github.com/thien94/vision_to_mavros) | Flight simulation, control or navigation work rather than the structural solver application. |
| [Predictive-Maintenance-of-Aircraft-Engine](https://github.com/archd3sai/Predictive-Maintenance-of-Aircraft-Engine), [T-MATS](https://github.com/nasa/T-MATS), [JetEngineAnalysis](https://github.com/Brandon-Campanile/JetEngineAnalysis), [huracan](https://github.com/alopezrivera/huracan), [OpenTurbofanArchitecting](https://github.com/jbussemaker/OpenTurbofanArchitecting) | Engine analysis / design / maintenance work, potentially evaluated under Prometheus. |
| [NeuralFoil](https://github.com/peterdsharpe/NeuralFoil), [NFoil](https://github.com/cayetanomarmur/NFoil) | Aerodynamics work, potentially evaluated under Whisper. Aerodynamic results could later supply structural loads through a validated transfer. |
| [usd-brep](https://github.com/NVIDIA-Omniverse/usd-brep) | Conditional exact-geometry USD exchange adapter. See the [source assessment and round-trip gate](USD_BREP_ASSESSMENT.md); retain current Gmsh/STEP/BREP and solver paths. |
| [rust](https://github.com/rust-lang/rust), [rea](https://github.com/morluto/rea) | General software exploration. The current Python/Tk application does not require either repo; reassess only for a specific capability. |

## Current implementation boundary

Original ANVIL code supplies the standalone UI/CLI, strict SI models, original
Gmsh reader, named boundary-condition compiler, mesh refinement/study orchestration,
validation, reporting, persistence and exports. SolidsPy supplies the FE backend.
Existing Python libraries such as NumPy, SciPy, Pydantic and Matplotlib serve
specific numerical/data/viewing roles. Future native solvers should normally
have isolated runs and explicit versioned interchange rather than be merged
into the UI's process or source tree indiscriminately.

## 012 direct meshing decision

The 36 original spreadsheet decisions remain unchanged. One additional upstream,
[Gmsh](https://gitlab.onelab.info/gmsh/gmsh), is integrated directly and optionally
at 4.15.2 for geometry generation. It is distinct from the deferred
external-grid-generators collection. The runtime inventory now contains the
17 selected spreadsheet entries plus Gmsh. Two spreadsheet repositories are
implemented (SolidsPy and MYSTRAN); Gmsh is a third integration outside the sheet.
See [012](ANVIL_012.md) for scope and acceptance and
[notices](../THIRD_PARTY_NOTICES.md) for licensing records.

## 016 addition outside the original sheet

User-selected PyCCX, native CalculiX, PyVista and VTK are now integrated in the
bounded 3D workflow described in [ANVIL 016](ANVIL_016_3D_SOLIDS.md). They are
recorded separately from the spreadsheet's 36 rows. Original use/hold/defer
classifications remain unchanged; preCICE follows the 3D milestone.
