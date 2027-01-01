# ANVIL 0.40.0 validation on Windows

30 December 2026 · [Build plan](BUILD_PLAN.md) · [Capability audit](CAPABILITY_AUDIT_2026-12-30.md)

## Scope and decision

The base was `17c64bab309c684385eceaeabf12be2b30d9f41d`, the tip of [PR #26](https://github.com/jcricha007/Anvil/pull/26). It includes the pending #16–26 series. These results apply to that series with the fixes described here. They do not certify an installed release or the current main branch.

**2,994 passed, 87 skipped, zero remaining failures or errors.** The original engineering inventory contained 2,951 cases in 305 modules. Four new workspace regression cases brought it to 2,955. The 126 repository and VALINOR checks bring the total to 3,081 distinct cases. Each row below uses the verified outcome for each case once. Repeated checks do not add to the total.

| Test area | Passed | Skipped | Total |
| --- | ---: | ---: | ---: |
| VALINOR and repository | 126 | 0 | 126 |
| COREWEAVE and laminates | 184 | 0 | 184 |
| Vibration and forced response | 478 | 3 | 481 |
| Heat and thermoelasticity | 273 | 19 | 292 |
| Pressure, transfer and coupling | 347 | 17 | 364 |
| Airframe, joints and fitted assembly | 310 | 2 | 312 |
| CAD, interchange, meshing and solids | 260 | 5 | 265 |
| Structural solvers and contact | 600 | 34 | 634 |
| Project, workflow, reporting and other checks | 416 | 7 | 423 |
| **Total** | **2,994** | **87** | **3,081** |

Rows group whole test modules by their main subject. Pressure transfer tests can exercise several solvers using manufactured data. Passing the interface checks does not qualify the upstream flow field or material.

## What ran

- Built the .NET 10 VALINOR bridge and staged ANVIL twice. Compared all 394 selected files byte for byte with the corresponding source revision on each build. Both builds passed the same 68 project, 34 review, 11 live bridge, 10 desktop and 3 standalone checks. The host suite used a separate local stage and offscreen Qt. The installed VALINOR application was left untouched.
- Built and unpacked the Python wheel twice. Checked the ZIP contents and all 385 package files against source, loaded the packaged Vulcan Rev 001 STEP, and reproduced the axial benchmark displacement of 8.0 × 10⁻⁶ m from the unpacked wheel.
- Exercised real Gmsh and CalculiX paths, including solids, bonded assemblies, contact, modal and forced response. The airframe shell, layered composite and shell panel modules passed 39, 22 and 27 cases respectively. These counts include input rejection, packaging and replay, alongside native solves.
- Checked pressure exchange and response using WHISPER-format OpenFOAM and SU2 records, plus COREWEAVE examples, coupon analysis, sandwich panels and the 3D envelope view. The pressure comparison used manufactured records. This run did not launch a live aircraft CFD campaign.

## Failures found and retested

- **Windows cleanup.** A locked mesher log could replace the original cancellation with a sharing violation. After archiving diagnostics, ANVIL now retries just the affected removal on Windows errors 32 and 33. If cleanup still fails, ANVIL records the directory and reports the error. A cancelled or failed job keeps its original exception. Four regressions cover transient and persistent locks, cancellation and unrelated access denial.
- **Deferred rendering.** The preset and result lifecycle tests had inspected hidden windows. They now show the offscreen viewport before checking its rendered contents or changing geometry and materials. The preset test also checks that a hidden viewport starts without preview actors or queued meshing. In the offscreen COREWEAVE test, Qt laid out the view but the VTK window measured 0 × 0. The test now sizes an empty offscreen window from its actual widget, then projects and selects opposite elements in zones B and A. All five workspace cases passed.
- **Box refinement.** The quality test requested local refinement on the startup STEP model. It now explicitly selects the generated box, checks one mesh request and confirms that the cylinder is rejected.
- **Cancellation timing.** A simulated import notebook could take longer than 300 ms to start. Its test now waits up to ten seconds for a marker written after its first flushed diagnostic. The test verifies startup, cancellation and retained output.
- **Native STEP output.** The adaptive and wing pressure modules encountered invalid Windows handles in Gmsh. The isolated runner now uses `--capture=sys` on Windows, matching the root pytest configuration and preserving native output in the process log. The runner's 14 checks and a separate ten-case run through the revised runner passed.
- **Transient and setup failures.** Windows denied a WHISPER staging-directory rename once. All four paired-flow cases passed in a fresh directory. The rename issue remains a repeatability risk. The parallel run also had timeouts in desktop workflows and cantilever meshing, and three UI processes exited without a report. Serial reruns and the final isolated contact study passed under the existing limits. Offscreen Qt could not capture the embedded viewport. Native Windows Qt completed the entire 3D workflow, including two eigenanalysis runs and the final viewport screenshot. Missing companion examples and optional Python packages were supplied in an isolated copy. Repeated Tk calls were separated by process when needed. No solver limits, physics, tolerances or test selections were relaxed.

## What remains unverified

| Unexecuted checks | Cases | What is missing |
| --- | ---: | --- |
| Native MYSTRAN | 21 | Executable for solver, beam, element, backend and study acceptance |
| Native Elmer | 6 | ElmerSolver 26.2 for fresh steady, transient and thermoelastic runs |
| Combined solver suite | 1 | Both MYSTRAN and Elmer |
| Kratos, FEniCSx and preCICE | 19 | Configured external runtimes, including coupled processes |
| MOOSE | 6 | Configured solver |
| General fluid–structure interaction | 7 | Independent native evidence |
| SolidWorks and nTop | 3 | Prepared licensed inputs and applications |
| oneMKL | 1 | Optional math runtime |
| Symbolic links | 15 | Windows permission to create links |
| Other operating systems | 8 | POSIX process, virtual environment and platform checks |
| **Total** | **87** | |

The four [engineering gates](BUILD_PLAN.md#four-engineering-gates) remain open. Joint strength needs measured fit and independent strain data. Vibration needs signed modes and decay data on the same restrained specimen. Thermal verification needs an independent ElmerSolver 26.2 replay of the prepared 423-node case and measured joint conductance. The WHISPER gate needs converged flight records for the same aircraft and conditions, structural comparison and a replayable live two-way run.

## Reproduction and evidence

Windows build 26300, Python 3.12.10, pytest 9.2.0, Gmsh 4.15.2, CalculiX 2.23, PyCCX 0.2.0, PySide6 6.10.2 and VTK 9.7.1. The available pytest and lxml (6.2.0) differ from the declared test and interchange extras. Package index access was unavailable. Supplemental dependencies came from source snapshots of SolidsPy 1.1.0.post1, EasyGUI 0.98.3, meshio 3.0.0, trimesh 5.1.1 and NetworkX 3.5. A clean install with the declared versions still needs a separate check.

The root pytest configuration selects only the repository tests. To exercise both suites, stage the bridge into an empty folder with [Stage-Anvil.ps1](../../../integration/valinor/Stage-Anvil.ps1), set `ANVIL_TEST_STAGE`, and run the root and engineering checks separately. The engineering suite requires the optional runtimes for the selected paths. Some integration fixtures expect sibling paths such as `software/coreweave/examples`, `aero/whisper/src` and `software/owned-process/src`. This run supplied those in a disposable copy and made the corresponding Python modules available to the test processes. The 1,158 tracked baseline files were checked against the copy and the final code changes verified byte for byte.

From the repository root in a configured environment, the following commands reproduce the host checks and the two native STEP modules. Use a new output folder for each run.

```powershell
python -m pytest -c pytest.ini -q -ra tests
Set-Location structures/anvil
$env:ANVIL_GMSH_TEST = '1'
python scripts/Test-IsolatedRegression.py --output "$env:TEMP/anvil-step-$(New-Guid)" --test-file tests/test_wing_pressure.py --test-file tests/test_fitted_adaptive.py --module-timeout 800 --timeout 1800
```

The full run used the native bootstrap in separate interpreters with isolated temporary folders, including individual Tk cases. Native opt-ins covered Gmsh, Qt, the viewer, airframe and panel shells, layered composites, forced response and COREWEAVE 3D. CalculiX used an explicit executable and one solver thread. The airframe replay used a retained native archive. The validation inventory reconciles 333 engineering jobs against collection plus the independent host report. It includes all original case IDs and all four new cases, with no previously executed case replaced by a skip. The first 333 jobs included 49 nonzero exits. Corrections and supplemental checks ran in separate processes, so the totals are a reconciled result across environments. Initial failures, rerun logs, JUnit output, the case inventory, file hashes and nine desktop screenshots were retained locally. No private run archives are part of this document.

## Storage recovery

After validation and documentation, cleanup removed 52,864 generated files across 56 paths in the test workspace. The files totaled 2,206,420,669 bytes (2.21 GB). This figure counts logical file sizes. It includes 124,292,552 bytes from earlier work and 2,082,128,117 bytes created during this validation. It is not a measurement of the net change in free disk space.

The removed files included temporary solver trees, duplicate stages and wheel builds, disposable dependency build copies and 30 migration payloads. All 1,069 payload objects were checked against Git. All 56 paths were confirmed absent afterward. Git connectivity and the retained evidence checks passed again. The active environment reproduced the benchmark, and all 174 fixture files remained. This cleanup left engineering reference runs and installed applications in place.
