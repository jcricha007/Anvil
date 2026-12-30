# ANVIL capability audit

This snapshot predates the installed wing, portable study, vibration, thermal and linked pressure changes. See the [current delivery status and open evidence](BUILD_PLAN.md#delivery-and-open-evidence) for the results of Z through AD and the manufactured AE checks.

30 December 2026 · [ANVIL 0.40.0 at 0a5345a](https://github.com/jcricha007/Anvil/tree/0a5345a32eaea81f856da3a4fd04542225522742) · [Forward build plan](BUILD_PLAN.md)

**Prioritize the installed wing-root load path.** The application can already solve a mechanical assembly and compare loads, modes, buckling, stresses and sensor locations without WHISPER. Historical aircraft runs show that balancing the applied loads can coexist with significant local stress changes. The immediate decisions concern joint geometry, restraint realism, mesh resolution and correlation.

## Findings in priority order

| Priority | Finding | Decision |
| --- | --- | --- |
| 1 | Wing-root peak stress is sensitive to the mesh and load footprint. The earlier local study reached stable displacement while the peak moved. | Hold peak-based sizing open. Reproduce the response at fixed sites with independent force and moment cases first (Z and AA). |
| 2 | The model supports joint stiffness, friction, slip, laminate limits and sensor comparisons. The earlier studies still call for measured joint properties, validated material limits and independent displacement readings. | Start coupon and fixture planning now (AB). Keep assumed values visible in every screening result (AD). |
| 3 | Saving a model in VALINOR can leave the installed assembly, evidence and results in separate folders. Some design and material links use the legacy host. | Test recovery after moving the working directory and prove revision identity on each handoff (AC and AD). |
| 4 | Pressure transfer can balance while the CFD result remains sensitive to grid or domain. | Verify the transfer with controlled fields first (AE). Review the flow separately at fixed structural resolution (AF) before assessing coupled motion (AG). |

## WHISPER dependencies

| Workflow | What ANVIL actually needs | Can work proceed while CFD runs are paused? |
| --- | --- | --- |
| **Mechanical structures** | ANVIL, a model and the appropriate numerical backend. A HELIX assembly needs the exported structural kit. | **Yes. No WHISPER installation.** |
| **Prescribed pressure** | A user-defined pressure, nodal forces or a manufactured surface. Mapping, sign, area, moment and virtual-work checks accept controlled inputs. | **Yes. No WHISPER installation.** Record the source as prescribed or synthetic. |
| **Materials, composites and test data** | Applicable material records, layup, fixture definition and measurements. Some imports require separate application packages. | **Yes. No WHISPER installation** unless the baseline includes captured CFD. |
| **Saved CFD evidence** | Matching WHISPER reader and owned-process dependency, the complete retained source and compatible geometry. | **Yes, with the reader.** No new flow run for an unchanged, accepted condition. A copied pressure array alone cannot pass replay. |
| **Live pressure handoff or new condition** | A completed current WHISPER run with matching design identity for the live handoff. A changed geometry or flight condition needs its own evidence. | **Requires a current result.** The mapping and refusal tests can run first. |
| **Two-way fluid–structure response** | The current paths use WHISPER checks, SU2_CFD, SU2_DEF and CalculiX. The preCICE path has additional Linux requirements. | **Requires paired execution.** Iteration, rollback and conservation tests can run with manufactured participants. |

### Where the dependency starts

- [Installed mechanics](../src/anvil/fitted_study.py) adds the [flight reader](../src/anvil/fitted_flight.py) only when the setup includes a flight. Gravity, acceleration, equipment, distributed forces, surface events and inertia relief have separate paths. Free-flight inertia relief is a structural equilibrium option. It does not predict aerodynamic trim.
- [Installed campaigns](../src/anvil/fitted_envelopes.py) reconstruct the baseline. A zero pressure multiplier on a flight-backed case still requires its evidence. Create a mechanical baseline with the flight omitted for independent work.
- [Pressure mapping](../src/anvil/fitted_pressure.py) can be tested with analytic packets. [Producer review](../src/anvil/whisper_exchange.py) checks a retained export. A reviewed coefficient history does not supply a distributed wall load. [Pressure preview](../src/anvil/pressure_workflow.py) inspects a bundle or captures one from the retained run before mapping.
- [Campaigns](PRESSURE_CAMPAIGNS.md) can reuse multiple retained sources. [Pressure histories](PRESSURE_LOAD_HISTORIES.md) apply prescribed factors to one fixed nodal pattern. They do not predict unsteady flow, follower pressure or flutter.
- The [closed-wall mesher](AIRCRAFT_PRESSURE_WORKFLOW.md) fills a verified exterior with a homogeneous solid for interface tests. For internal load paths, start from the [HELIX structural kit](HELIX_INSTALLED_ASSEMBLY.md), with actual members, interfaces, mass and restraints.

## Capability and limits

The source inventory contains 353 Python files under the ANVIL package, 282 application test modules and 52 JSON examples. An import scan found direct WHISPER imports in 18 package files. The call paths above determine the dependency of a particular analysis. The inventory does not measure engineering readiness.

| Area | Implemented | Current limit or verification need |
| --- | --- | --- |
| Geometry and meshing | STEP, IGES and BREP inspection, body selection, Gmsh solid meshing, Vulcan preset, local sizing and through-wall probes. [Quadratic workflow](HELIX_QUADRATIC_REFINEMENT.md) | Verify body, units, element quality, thickness resolution and the displacement of common physical points. Mesh generation alone cannot establish this. |
| Planar and solid analysis | Plane stress, beams, frames, static 3D solids, eigenanalysis, nonlinear static studies, contact and forced dynamics. [Application guide](../README.md) | External runtimes vary by problem. The installed solver uses its own elastic assembly. CalculiX provides separate native workflows and a bounded independent comparison. |
| Installed assembly | C3D4 and straight-sided C3D10, distributed bonds and bearings, connector routes, clearance and clamp trials, equipment loads, physical restraints or inertia relief. [Distributed joints](HELIX_DISTRIBUTED_JOINTS.md) | Graph reachability cannot establish capacity. Measure joint stiffness, preload, bond geometry, support compliance and slip. [CalculiX comparison](../src/anvil/fitted_crosscheck.py) excludes floating pins and flexible equipment. |
| Load cases and dynamics | Separate factored cases, envelopes, consistent mass, installed point masses, restrained natural frequencies and elastic buckling. [Installed studies](INSTALLED_ENGINEERING.md) | Keep governing cases distinct. Rotary equipment inertia, postbuckling, evolving contact and follower loads are outside those eigenstudies. |
| Shells and composites | [Joined curved shells](airframe-shells.md), laminate section response, [rectangular layered C3D20 panels](LAYERED_COMPOSITE_FE.md), COREWEAVE zone import and [section return](COREWEAVE_RETURN.md) | These idealizations do not automate a complete curved aircraft laminate. Installed [material substitutions](../src/anvil/fitted_sections.py) require C3D4 and run separately from the original modal baseline. |
| Strength and durability | [Source-bound margins](STRENGTH_ASSESSMENT.md), signed ply maximum stress, proportional fully reversed fatigue with bounded S–N data, fixture and sensor comparisons | Material identity and elastic stiffness do not supply allowable values. Delamination, progressive damage, mean-stress effects and life under general multiaxial loading require additional models and test evidence. |
| Thermal and specialist backends | Steady and transient conduction, thermoelastic studies, optional Kratos, FEniCSx and MOOSE workflows. [Backend history](BUILD_PATHWAY.md) | Separate runtime and problem-specific acceptance apply. Fresh solver installations were outside this audit. |
| Fluid–structure interaction | [One-way pressure](WHISPER_ONE_WAY_COUPLING.md), [general quasi-static iterations](general-fsi.md) and the [preCICE benchmark](WHISPER_TWO_WAY_COUPLING.md) | Prior benchmarks cover bounded cases. One accepted equilibrium window does not establish transient aeroelastic behavior. |

## VALINOR boundary

The four integration PRs are on ANVIL main. VALINOR can launch the native editor. The independent [project browser](../../../integration/valinor/README.md) also works on closed project copies.

- **What travels.** The [input registry](../src/anvil/valinor_models.py) recognizes 51 model kinds plus two shell drafts. The [live session](../src/anvil/valinor_live.py) edits four kinds covering static solids, modal or buckling requests, nonlinear static requests and structural projects. A review record contains identity and counts. It cannot restore an entire solved study.
- **What must be retained.** [Installed assembly previews and solutions](../src/anvil/fitted_study.py) have separate files and replay checks. Keep the kit, external evidence and result directory. Saving an editable model does not collect those files. A pressure review on the active solid and an installed assembly's pressure selection are distinct workflows.
- **App boundaries.** HELIX supplies geometry and an optional companion kit. The FOUNDRY card importer in [installed substitutions](../src/anvil/fitted_sections.py) still imports a SKYFALL compatibility module. [Installed flight selection](../src/anvil/fitted_ui.py) still has a SKYFALL-specific shortcut and a manual folder picker. Verify each receiving action and its saved revision before counting it as automatic synchronization.
- **Audit repair.** The optional [view probe](../../../tests/valinor-view/ReviewProbe.cs) failed to compile against the current startup-progress callback. The test now supplies a diagnostic writer. The [capsule replay test](../tests/test_general_fsi.py) also expected WHISPER's test tree in the old repository layout. It now admits an Euler case through the producer API with a mesh from ANVIL's own fixtures. Both changes are confined to tests.

## Numerical evidence

### Fresh mechanical checks without WHISPER

The 10 mm cube under 400 N reproduced 0.020 mm extension, −400 N reaction and 0.004 J strain energy with both element orders. The separate 80 × 10 × 10 mm pure-bending prism has an exact end displacement of −0.064 mm.

| Element | Layers | Tetrahedra | End displacement (mm) | Relative strain-energy error |
| --- | ---: | ---: | ---: | ---: |
| C3D4 | 1 | 48 | −0.015414 | 75.67% |
| C3D4 | 2 | 384 | −0.035084 | 44.99% |
| C3D4 | 4 | 3,072 | −0.052719 | 17.53% |
| C3D10 | 1 | 48 | −0.064000 | < 0.000001% |
| C3D10 | 2 | 384 | −0.064000 | < 0.000001% |

The prism's exact displacement is quadratic. This explains the close C3D10 match and motivates comparing both orders under bending. It gives no error bound for joints or thin aircraft skins.

Reproduce from the repository root with the workbench environment activated.

```powershell
$env:PYTHONPATH = (Resolve-Path .\structures\anvil\src).Path
python -c "from anvil.fitted_validation import axial; print([axial(q) for q in (False, True)])"
python -c "from anvil.fitted_benchmark import benchmark; print([benchmark(n, quadratic=q) for q in (False, True) for n in ((1, 2) if q else (1, 2, 4))])"
```

### Fresh comparison with CalculiX 2.23

The comparison used the [two-member bonded fixture](../tests/test_fitted_assembly.py) with a restrained member and identical mesh inputs to [compare the fields](../src/anvil/fitted_crosscheck.py). The mesh generator was replaced by the test's two-tetrahedron mesh for this comparison. The two checks in [linear verification](../tests/test_fitted_verification.py) and [quadratic verification](../tests/test_fitted_quadratic.py) require relative L2 differences below 0.00001.

| Element | Displacement field | Von Mises stress field |
| --- | ---: | ---: |
| C3D4 | 3.35 × 10⁻¹⁶ | 0 at reported precision |
| C3D10 | 1.58 × 10⁻⁷ | 2.00 × 10⁻⁸ |

The solvers agree for this small shared idealization. A separate run checked joined skin, rib and spar shell kinematics using a fresh native archive. Neither check validates the stiffness of an actual bond.

### Historical aircraft findings to reproduce

| Existing study | Recorded result | Implication for the next build |
| --- | --- | --- |
| [59-member global refinement](HELIX_NUMERICAL_VERIFICATION.md#worked-willow-case) | With fixed aerodynamic loading, the last step changed movement by 14.8%, peak stress by 27.1% and energy by 11.8%. The peak moved 173.1 mm to another member. | Match physical sites before comparing stress. Compare support and joint models independently of CFD. |
| [Local wing-root study](INSTALLED_ENGINEERING.md#aircraft-evidence-and-remaining-verification) | At the last refinement, P95 changed 0.38%, peak stress changed 18.62% and its location moved 6.28 mm. | Keep the two competing sites under review. A stable percentile cannot clear the peak. |
| [Fixed structural mesh, changed CFD grid](HELIX_NUMERICAL_VERIFICATION.md#cfd-refinement-at-fixed-structural-resolution) | Vertical force fell 2.62% and lateral force changed from −8.21 N to +4.76 N. | Check flow resolution, domain and symmetry before accepting the aerodynamic condition. Compare small lateral forces in absolute units. |

In the [fixed wing region](HELIX_INSTALLED_ASSEMBLY.md#follow-up-on-the-fixed-right-wing-region), the final refinement changed displacement by only 0.15% while the peak rose from 4.427 to 5.440 MPa. The reported 18.62% uses the finer value as denominator. At the finest peak cell the adhesive contributed 11.72 N of nodal force norm and the assumed spar seat contributed 0.019 N. Those are local diagnostics. They cannot establish the total load split across the joint.

These records came from prior studies. The original aircraft studies and hardware tests were not repeated in this audit. Use the [build plan](BUILD_PLAN.md) to track new evidence.

## Regression record

This was a targeted Windows audit of 42 application test modules and five repository-level modules. The environment used CPython 3.12.10, pytest 9.2.0, Gmsh 4.15.2, PySide6 6.10.2 and .NET 10. The project bridge and hosted review probe were built against the current VALINOR engineering sources. The solver archive and binary matched the [CalculiX 2.23 pins](../scripts/Install-CalculiX.ps1).

**703 passed, 14 skipped, no outstanding failures.** Each parameterized test is counted once across initial runs and reruns. A pass is assigned to the first group below in which it passed. The groups describe which packages were present. They do not imply that every test used every installed package.

| Environment | Distinct passes | Coverage |
| --- | ---: | --- |
| Standalone and VALINOR, no WHISPER | 126 | Launch, staged workbench, project transfer and revisions, live session, recovery, real WebView2 review |
| Application checks, no WHISPER | 425 | Installed mechanics and loads, mesh refinement, shells, structural projects, analytical fields, Qt controls and independent solver comparisons |
| With [WHISPER ff64ca4](https://github.com/jcricha007/Whisper/tree/ff64ca4570e04ac484a247f49237d4ccd5eeb6d8) and owned-process | 152 | Manufactured source capture, replay, pressure scaling, transfer, campaigns, histories and coupling checks |

Nine coupling tests raised missing-import errors in the initial mixed run without WHISPER. They passed with the reader available. Keep those tests in the integration group. The airframe and pressure Qt workflows timed out during concurrent runs and passed on focused reruns with the original 90-second subprocess limits. The overflow warnings came from intentional invalid-geometry tests.

Seven checks needed retained native coupled evidence, four needed POSIX process support and one each needed oneMKL, the legacy SKYFALL material module or Windows symlink privileges. No new CFD, paired fluid–structure solve, signed installer test or physical measurement was performed.

### Focused checks for the next build

From the repository root with the workbench and test dependencies installed, run the mechanical sample first in an environment without WHISPER. Set `ANVIL_CALCULIX_EXECUTABLE` to the pinned executable for the independent comparisons. Review skip reasons on every run.

```powershell
$t = "structures/anvil/tests"
$env:ANVIL_GMSH_TEST = "1"
python -m pytest -q -ra "$t/test_fitted_assembly.py" "$t/test_fitted_quadratic.py" "$t/test_fitted_verification.py" "$t/test_fitted_adaptive.py::test_verified_automatic_series"
```

Switch to an environment with the producer packages described in the [setup guide](../../../README.md#optional-connections) for the integration checks.

```powershell
$t = "structures/anvil/tests"
python -m pytest -q -ra "$t/test_fitted_flight.py" "$t/test_pressure_exchange.py" "$t/test_cfd_transfer.py" "$t/test_general_fsi.py" "$t/test_fsi_coupling.py"
```
