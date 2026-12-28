# ANVIL 025 — conforming bonded assemblies

Version 0.25.0, based on main after [024 integration PR #254](https://github.com/Project-Oxcart/Project-Oxcart/pull/254)
merged at `76a9c9faf9dd539eb2edbd598dd462bed0c20685`. Development began from
`f28c6f2065b1f3aea02c35c232c72f4660900eb9`. This increment adds separate material
ownership and explicit perfect bonds to small-displacement linear static solids.
It uses the existing Gmsh 4.15.2, CalculiX 2.23 and PyCCX 0.2.0 dependencies.

## Delivered behavior

`BondedAssemblyCase` partitions a conforming C3D10 volume mesh into 2–8 named,
face-connected bodies. Each element belongs to exactly one body and one isotropic
elastic material. Every shared face between bodies needs an explicit named
`BondedInterface`. Matching global interface nodes provide identical displacement
degrees of freedom on both sides. Coincident coordinates alone do not create a bond.

Each body has its own CalculiX element set, material and solid section. The common
static runner retains bounded subprocess execution, cancellation, native diagnostics
and short Windows working directories. It now also checks the completed archive's
size and confirms that the executable did not change during the solve.

The input contract rejects missing/duplicate element assignments, disconnected
bodies, undeclared or duplicate bonds, edge/point-only node sharing, intersecting
bond junctions, nearly incompressible materials (`nu > 0.49`), and loads or supports
on interface nodes. Loaded exterior faces must not touch an interface. The last
restriction keeps external force ownership unambiguous in this first release.

`BondedBarRequest` meshes 2–8 serial rectangular segments with a common cross
section using Gmsh OCC fragmentation. Each segment keeps its own length, name and
material. Tension and signed cantilever end-load presets are available. Request
identity, body bounds/volume, material ownership and boundary conditions are
checked after meshing. The full case can also be supplied as a conforming mesh
and explicit body partition in JSON. Arbitrary CAD assembly import, remeshing
with custom assignments, and a graphical assembly editor remain future work.

## Physical evidence and result meaning

Verification uses each element's assigned material for the constitutive check.
The existing displacement/strain, stress, energy, global force/moment and native
reaction checks remain active. Body-local volume integration of native stress
recovers the consistent nodal forces at each bond. Each interface checks nodal
action/reaction, and each body checks force and moment balance including its
applied loads, support reactions and interface forces. Relative checks use the
global applied/reaction force scale and model span, with a limit of `2e-4`.
Moments use the mesh-node centroid as their common recorded origin.

These are consistent nodal force resultants, **not pointwise interface tractions**
or an adhesive/contact failure criterion. Continuity is enforced by shared DOFs;
these checks do not qualify a nonmatching tie algorithm. Infinitesimal rigid-motion
and piecewise affine two-material patch tests supply independent analytical fields.

Assembly results, plots and exports retain all four native integration-point
stresses per C3D10 element. FRD nodal stresses are retained only in the raw evidence;
they are not presented as assembly stress because native nodal averaging can mix
material contributions. CSV includes nodal displacement/reaction, labelled IP
stress, bond-node forces and body/bond summaries. VTU includes body IDs, body names,
displacement/reaction, and all four IP stress tensors and von Mises values per cell.
The 3D view uses separate IP markers instead of mapping stress onto shared nodes.

Reopening verifies the complete file inventory, checksums, request/deck binding,
native version/completion, and recomputes all results from native output. Failed,
cancelled, incomplete or oversized runs cannot open as checked results. Exports
reverify the evidence against the displayed snapshot and must go outside the
archive. This provides consistency checking, not a signature of authorship.

## Entry points

In the 3D workbench, select **File → Run bonded assembly request**, then
`examples/bonded-bar.json` or a prepared `bonded_assembly` case. The cancellable
background job opens the checked body/bond review. The active editable model
remains intact. **File → Review checked bonded assembly** opens an existing run.
The Qt tables work without VTK; **Spatial results → Open 3D assembly view** loads
the optional viewer for body colors, displacement, IP stress, probes and bond nodes.
Deformation scale affects display coordinates only.

```powershell
python -m anvil schema bonded-bar
python -m anvil schema bonded-assembly
python -m anvil mesh-bonded-bar examples/bonded-bar.json --output runs
python -m anvil run-bonded-bar examples/bonded-bar.json --output runs
python -m anvil solve-assembly PATH_TO_CASE_JSON --output runs
python -m anvil export-assembly-input PATH_TO_CASE_JSON --output runs
python -m anvil inspect-assembly-run PATH_TO_CHECKED_RUN
python -m anvil export-assembly-csv PATH_TO_CHECKED_RUN --output exports
python -m anvil export-assembly-vtu PATH_TO_CHECKED_RUN --output exports/assembly.vtu
python -m anvil.assembly_review_ui PATH_TO_CHECKED_RUN
```

Native execution uses `--executable` or `ANVIL_CALCULIX_EXECUTABLE`. JSON timeout
is per native process; it is not a combined mesh-plus-solve deadline. Mesh budgets
remain 30,000 nodes and 12,000 elements; static archives allow at most 64 files,
64 MiB per file, and 512 MiB in aggregate. These limits bound the supported model,
not the accuracy of a given discretization.

## Native benchmarks

`acceptance-assemblies --require-native` performs four fresh solves:

| Check | Reference / observation on Linux CalculiX 2.23 |
| --- | --- |
| Two-material axial bar, coarse and fine | `L1=0.04 m`, `L2=0.06 m`, `A=0.0004 m²`, `E1=70 GPa`, `E2=210 GPa`, `nu1=nu2=0`, `F=1000 N` |
| End displacement | `F/A × (L1/E1 + L2/E2) = 2.142857142857143e-6 m`; native `2.142857e-6 m`, relative error `6.67e-8` |
| Interface force and energy | Left body `+1000 N` in X, right body `−1000 N`; energy `0.5 F u = 0.0010714285714285715 J`; both within `2e-4` |
| Refinement | 194 → 326 elements; unchanged rounded native end displacement for this exactly representable axial patch |
| Homogeneous bonded cantilever versus monolithic | Identical geometry/mesh, `E=70 GPa`, `nu=0.3`, `Fz=−100 N`; nodal displacement arrays agree to native output precision |

The zero Poisson ratio materials are verification choices. These references do
not establish general stress convergence, engineering material data, contact
behavior, or arbitrary CAD fidelity. An additional native test checks a three-body
chain with two bonds and different moduli. Cantilever tests independently check
the transferred transverse force and moment. Pre-cancelled mesh/solve diagnostics
are retained and refused by the checked reader.

Official Linux executable SHA-256:
`31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
The recorded two-material fixture was generated with that executable and version
0.25.0. It is parser/replay regression evidence, not qualification of a user's
installed executable. See the fixture README for provenance.

## Validation and Windows gate

Local validation: **771 passed / 109 skipped / 880 collected** in the full suite;
**84 passed** in the focused suite with desktop routing enabled; **5 passed** in
the opt-in assembly/static native gate. The four-solve `acceptance-assemblies`
command separately reported `benchmarks_passed`. Python 3.12.14, the full optional
desktop/native package set, and Linux CalculiX 2.23 were used. `compileall` and
source whitespace checks passed; fixed-width native fixture whitespace is
preserved. A checkout with `core.autocrlf=true` also reproduced every assembly
fixture byte; `.gitattributes` requires LF for the native evidence on Windows.
Final source identity is recorded in the PR.

Headless Qt checks exercise real widgets, VTK data/actors, routing, late
cancellation and close-during-job behavior; they do not establish Windows OpenGL
rendering quality. PowerShell syntax is parsed here; the script's actual Windows
execution remains John's gate. No GitHub Actions workflow was changed or dispatched.

From a fresh checkout of the PR head, run:

```powershell
& .\scripts\Test-BondedAssemblies.ps1 -DesktopChecks -NativeChecks -Launch
```

The script installs a fresh Python 3.12 environment, runs focused/full suites and
desktop routing, runs the native benchmarks, records `validation-summary.json`,
and opens the **fresh coarse two-material archive**. Without `-NativeChecks`,
launch uses the recorded fixture and does not claim native qualification.

Manual review after a successful script run:

1. Confirm two bodies and their 70/210 GPa materials. The right body's peak
   displacement is approximately `2.142857e-6 m`. Inspect the left support reaction
   and the bond's equal/opposite 1,000 N forces.
2. Open Spatial results. Rotate the model, switch body/displacement/IP-stress
   fields, and highlight the bond nodes. Change element/Gauss-point probes across
   the body boundary. Change deformation scale and confirm physical probe values
   stay fixed while the geometry moves.
3. Export CSV and a new VTU outside the archive, close and reopen the archive.
   Review values should reproduce. The prepared JSON run entry remains available
   in the main workbench; its background job supports cancellation.

025 Windows execution and manual visuals are pending. John's successful 024
software/native runs remain recorded separately; no 024 manual study-view
confirmation is inferred from that report.

## Boundaries and next work

This is linear elastic static analysis with conforming perfect bonds. It adds no
separation, sliding, adhesive thickness, contact/friction, plastic assembly model,
thermal assembly solve, modal assembly solve, nonzero prescribed displacement or
general failure prediction. Physical residual checks do not replace mesh and
material/connection qualification.

The body/material/connection contract provides the base for 3D steady thermal
conduction with composite-wall heat-balance benchmarks. Sequential thermoelastic
response and modal mass/participation/mode matching remain explicit subsequent
milestones. General connection authoring and nonzero prescribed displacement must
precede unilateral contact qualification. See the [roadmap](ROADMAP_2026-10-28.md).

## Primary references

- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf): C3D10, `*ELASTIC`,
  `*ELSET`, `*SOLID SECTION`, and native `*NODE FILE` / `*EL PRINT` conventions.
- [Gmsh reference manual](https://gmsh.info/doc/texinfo/): OpenCASCADE Boolean
  fragments, conforming interfaces and the `occ.fragment` output entity map.
- [Official CalculiX 2.23 Linux distribution](https://www.dhondt.de/ccx_2.23.tar.bz2).
