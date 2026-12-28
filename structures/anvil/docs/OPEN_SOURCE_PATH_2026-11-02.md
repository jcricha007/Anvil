# ANVIL open-source resources and development path

Decision recorded 2026-11-02 after ANVIL 029 / PR #293. The 2026-10-28
starred-repository audit (`STARRED_REPOSITORIES_2026-10-28.md` in OXCART) covered 66 public
stars at that time, not the entire open-source FEA ecosystem. This follow-up
reviews selected primary documentation; it is not a fresh exhaustive stars audit
or an approval to copy every candidate's code/examples.

## Resource decisions

| Resource | Existing role and useful next work | Decision |
| --- | --- | --- |
| [CalculiX 2.23](https://www.dhondt.de/ov_calcu.htm) and [manual](https://www.dhondt.de/ccx_2.23.pdf) | Existing structural engine. Prescribed translations, contact, springs/couplings, harmonic/transient dynamics and additional elements/materials remain available upstream. | Keep native solves in CalculiX; expose and independently qualify bounded workflows. 030 uses documented *BOUNDARY semantics, including the requirement that inhomogeneous constraints occur inside the step (7.4.2). |
| [Gmsh](https://www.gmsh.info/doc/texinfo/gmsh.html) | Existing mesh/CAD adapter. Size fields permit local refinement; getElementQualities provides Jacobian/shape measures. | Next mesh milestone: named-region refinement, quality display, stable assignment checks and CAD convergence studies. No automatic claim of mesh independence. |
| [PrePoMax](https://prepomax.fs.um.si/), [features](https://prepomax.fs.um.si/features/), [documentation/examples](https://prepomax.fs.um.si/documentation/) | CalculiX-oriented pre/postprocessor with geometry/mesh selections, assembly connections, materials, steps and history review. | Evaluate as a workflow and external comparison reference alongside 030. ANVIL retains its own Qt architecture and archive checks. No PrePoMax code, model or binary is imported in 030. |
| [Elmer](https://www.nic.funet.fi/index/elmer/doc/ElmerModelsManual.pdf) | Existing steady heat solver. Transient conduction, temperature-dependent properties and radiation offer substantial further scope. | Separate transient thermal milestone with time-integrated heat balance and timestep/mesh studies. Radiation requires separate nonlinear qualification. |
| [pyNastran](https://github.com/SteveDoyle2/pyNastran) | Candidate BDF/OP2/OP4 interface, not currently a dependency. | Evaluate a specific MYSTRAN/Nastran interchange need, card/result support and round trips before adoption. |
| [MFront/MGIS](https://thelfer.github.io/mgis/web/index.html) | Constitutive-behaviour infrastructure for solver developers, not currently an ANVIL backend integration. | Advanced-material research candidate; first establish a supported solver interface and physical benchmarks. Not a drop-in material switch. |
| [USD BRep](USD_BREP_ASSESSMENT.md) | Conditional external CAD exchange experiment. | Preserve the previous hold until a concrete USD exchange workflow warrants a round-trip prototype. |

PrePoMax's [official downloads/source page](https://prepomax.fs.um.si/downloads/)
identifies the upstream source as https://gitlab.com/MatejB/PrePoMax and states
GPL version 3. The GitHub ISCPC repository is a mirror, not the primary upstream.
Before admitting external source, binaries or examples, record the exact revision,
applicable component terms, Windows installation path and measured interoperability.
No new dependency is admitted by this resource note.

## PrePoMax comparison assessment

The relevant documented patterns are explicit node/element/surface sets,
geometry-driven assignments, separate load steps and material/connection editing.
030 applies these general workflow ideas through ANVIL's existing contracts:
named mesh selections, independent load cases, a material/bond editor, and
reaction-versus-prescribed-movement review. No arbitrary nonmatching tie or
contact capability is inferred from PrePoMax's feature list.

PrePoMax and ANVIL can run the same CalculiX solver. Agreement between their
prepared cases can check setup and interpretation, but is not independent solver
validation. Analytical references and ANVIL's native-field checks remain required.
A live PrePoMax cross-application comparison has not been performed.

## Planned delivery sequence

1. **030 — prescribed-displacement projects.** Linear elastic single solids and
   existing conforming bonded assemblies; per-axis imposed translations with
   simultaneous supported forces; moving-support work, reaction summaries,
   independent scaled cases, named mesh selections, material/bond editing,
   checked comparisons/plots, save/reopen, CSV/VTU and Windows acceptance.
2. **Mesh preparation.** Gmsh local refinement and quality tools; preserve or
   explicitly invalidate assignments when topology changes. Extend CAD studies
   after region identity is demonstrably stable.
3. **Frictionless contact.** Unilateral opening/closure and separate force,
   penetration, mesh and penalty sensitivity qualification. Friction follows
   independently. Existing shared-node bonds do not qualify either feature.
4. **Transient thermal.** Density/heat capacity, time-dependent boundary data,
   stored energy, time-integrated heat budgets and timestep sensitivity.
5. **Forced dynamics.** Damping definitions, harmonic/modal response and modal
   truncation, followed by transient response and time-resolution checks.
6. **Advanced materials/interchange.** Address concrete cases using broader
   native models, pyNastran or a qualified constitutive interface where justified.

Nonlinear displacement control, thermal/prestressed extensions of nonzero
constraints, arbitrary CAD assembly connections and general remesh assignment
transfer require additional qualification; 030 does not silently enable them.
Keep ANVIL independently runnable. John reviews Windows results and merges.
Use local validation and [skip ci] commits; do not dispatch paid Actions.

## November 5 delivery status

030 and 031 are merged with Windows acceptance. 032 uses the existing CalculiX
2.23 and Gmsh adapters for a bounded planar, zero-Poisson frictionless contact
workflow; no additional solver dependency was introduced. See the
[032 qualification and limits](ANVIL_032_FRICTIONLESS_CONTACT.md). Six fresh native
benchmarks pass; Windows acceptance remains pending. Broader contact geometry
and material response still require qualification before general assembly use.
PrePoMax remains a workflow/comparison reference, while Elmer transient thermal
and forced dynamics remain the next separate physics tracks.

033 continues the existing CalculiX/Gmsh path with equal-modulus Poisson contact
and mesh/penalty sensitivity studies; no additional dependency is introduced.
See [the supported scope and evidence](ANVIL_033_CONTACT_STUDIES.md). General
contact and the Elmer transient thermal/forced-dynamics tracks remain open.

034 starts the transient thermal track using the existing Elmer 26.2 runtime:
constant per-body density/heat capacity/conductivity, time histories, BDF1,
consistent nodal storage and per-step/integrated heat budgets, checked spatial
review and three-level timestep studies. The HeatSolveVec module's explicit
64-point tetrahedral integration was qualified against exact capacity integrals;
no new dependency or third-party source is admitted. See
[034 scope, analytical references and Windows gate](ANVIL_034_TRANSIENT_THERMAL.md).
PR #314 / 033 and PR #317 / 034 are merged. John reported the 034 merge after
the Windows desktop path comparison fix; a fresh full Windows pass count was not
separately supplied.

## November 6 delivery status

[035](ANVIL_035_FORCED_DYNAMICS.md) implements the first bounded forced-dynamics
workflow through existing CalculiX 2.23: initially resting elastic C3D10 solids,
one piecewise-linear force history, constant modal damping, checked native
physical-time fields, work/energy comparison and three-level mode-count studies.
Native zero/step/pulse, decay/conservation, force scaling and sample-spacing
references pass. Live Windows acceptance remains pending. No new dependency or
third-party source is imported.

The planned dynamics sequence now starts with transient modal response. Frequency
response, base motion, multiple force channels and general direct integration
remain separate extensions. Sampled peak resolution and mesh sensitivity must
not be inferred from a passing mode-count comparison. Radiation, variable thermal
properties, contact resistance, transient thermoelasticity and higher-order or
adaptive thermal integration also require separate qualification.
