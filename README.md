# ANVIL

ANVIL is a standalone finite element analysis workbench. Use the 3D desktop to inspect CAD, generate a structural mesh, assign materials and loads, and review results. The classic desktop handles 2D studies. Both desktops and the command line use the same Python package.

See the [current build plan](structures/anvil/docs/BUILD_PLAN.md) and [capability audit](structures/anvil/docs/CAPABILITY_AUDIT_2026-12-30.md) for the structural priorities, test evidence and WHISPER dependencies.

For a reproducible structural example, start with the [four-member wing](structures/anvil/docs/WING_REFERENCE.md). Open a solved case under **Loads and CFD → HELIX installed assembly → Studies** to review [vibration](structures/anvil/docs/INSTALLED_VIBRATION.md), [thermal response](structures/anvil/docs/INSTALLED_HEAT.md), [joint measurements](structures/anvil/docs/FIXTURE_CORRELATION.md) or an optional [WHISPER pressure contribution](structures/anvil/docs/INSTALLED_PRESSURE.md).

## Printed HELIX components

Choose **Geometry → HELIX printed CAD** and open `printed.json` beside its STEP files. Select one component. The preview displays the manufacturing settings and installed position. Generate a **Thin features** mesh, check its mass against CAD, enter reviewed elastic data, and select supports and loads as for other solid studies. Use the full deposited material density. The STEP already contains the voids.

Open the same kit with `python run_anvil.py --open printed.json`. For a headless mesh and mass check, use `python run_anvil.py --cli mesh-printed printed.json --part Wing.Web --size-mm 0.65` with your own component name and mesh size. To run a CalculiX screening case, add all three parameters `--young-gpa`, `--poisson` and `--cantilever-n`, each followed by its value. This clamps the minimum X face and distributes the signed Z force over the maximum X face. Both faces must be planar. Use the workbench for other loads. The JSON response gives the run folders and mass comparison.

The kit binds each printed profile, mass properties and slice evidence to the STEP. Changing the STEP or its record requires a new export. The reader checks millimetres, density, aggregate CG and central inertia, then checks CAD and mesh volumes. Mesh limits still apply. Check convergence across each thin wall. This workflow uses one bonded component. Aircraft joints and restraints from a separate assembly require their own study.

### Directional print screening

1. Open the kit, generate the mesh, then select **Setup → Save print card template**. This creates a blank JSON card tied to the selected STEP and its HELIX print assignment. Fill in the property source and the applicable print and test conditions. Use properties for deposited material. Applying bulk low-infill coupon properties to explicitly modeled webs can count the voids twice.
2. Supply three values in every array. Use positive magnitudes and MPa for all moduli and limits. Supply `poisson` as dimensionless signed ratios. Each pair ij denotes transverse contraction j under uniaxial tension i. The reciprocal terms follow from symmetric compliance. The card must give positive definite compliance.
3. Use `axis1_deg` to define material axis 1 counterclockwise from printer X in the XY bed plane. Axis 2 is perpendicular in the bed and axis 3 follows build Z. HELIX rotates the aircraft about X, Y and Z in that order. Use a tested effective direction for this print process. The solver never infers it from the infill angle.
4. Assign supports, loads and a CalculiX 2.23 executable. Use **Static** and **Solve with print card**. The directional calculation uses the card in place of the regular isotropic material controls. Ordinary Solve still requires isotropic inputs.
5. Inspect **Print utilization** and **Interlayer utilization**. The plots show the largest ratio of stress demand to the corresponding limit at any of the four Gauss points of each tetrahedron. Values above one exceed an input limit. The inspector gives the controlling mode and one-based native element and point. The JSON includes aircraft coordinates in mm and reserve factors. CSV uses zero-based element indices. Open a checked run to recompute the results from its native output.

| Card fields | Array order |
| --- | --- |
| `young_mpa`, `tension_mpa`, `compression_mpa` | 1, 2, 3 |
| `poisson`, `shear_modulus_mpa`, `shear_limit_mpa` | 12, 13, 23 |

For a headless cantilever, use `mesh-printed` with `--print-card card.json --cantilever-n -1` and omit the isotropic options. For custom loads, use an existing SolidCase request for the matching mesh. Both commands use the same bounded solver and physical checks as the desktop.

```powershell
python run_anvil.py --cli solve-print printed.json request.json card.json --executable $ccx
python run_anvil.py --cli inspect-print $runFolder
```

Solver consistency and strength limits are separate. Check `print_strength.limit_exceeded` even when the solver succeeds. The screen checks opening, compression and both sliding directions independently. One orthotropic frame covers the entire solid. Local road turns, mixed-mode interaction, growth of interlayer cracks and process defects are outside the model. Confirm material applicability, print orientation, loads and mesh convergence before interpreting peaks.

## Start on Windows

Use 64-bit CPython 3.12 with Tk. Open PowerShell in the repository root and create an environment for this checkout.

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e ".\structures\anvil[workbench3d]"
& $python .\run_anvil.py --check
& $python .\run_anvil.py
```

The check imports both desktop interfaces, verifies the bundled Vulcan Rev 001 STEP against its preview and solves an 80 mm elastic prism in Python. The expected axial extension is 8 µm. No display, SKYFALL installation or external solver is needed for the check.

The 3D desktop opens on the Vulcan wireframe. Under **Geometry**, inspect the preset or select a different STEP, IGES or BREP file. Under **Mesh**, generate the volume mesh before selecting restraints and loads. For a static solid solve, configure a separate CalculiX 2.23 executable under **Solve**. The preview and mesh alone do not establish structural performance.

## Other entry points

| Command from the repository root | Purpose |
| --- | --- |
| `python run_anvil.py --2d` | Open the classic Tk desktop. Install the package's `solidspy` extra for its default 2D solver. |
| `python run_anvil.py --cli --help` | List analysis, import, export and review commands. |
| `python run_anvil.py --cli demo tension.json --mode tension` | Write a sample tension case into the current directory. |
| `python run_anvil.py --version` | Print the application version without starting a desktop. |

Use the virtual environment's Python for these commands. Installing the package also provides `anvil-3d`, `anvil-gui` and `anvil`. See the [application guide](structures/anvil/README.md) for workflow details, [examples](structures/anvil/examples) for input files and [structural verification](structures/anvil/docs/HELIX_NUMERICAL_VERIFICATION.md) for the scope of the numerical checks.

## Optional connections

For [VALINOR project exchange](integration/valinor/README.md), open **Exchange → VALINOR project copies** in 3D, or **VALINOR** in the structural editor or classic desktop. You can inspect project history, extract a model or save edits to a new project. Build the optional bridge before working with `.valinor` files.

```powershell
& $python run_anvil.py --open .\structures\anvil\examples\structural-project.json
& $python run_anvil.py --open .\Frame.valinor
```

Use `--valinor preview` with a native model for a headless check without a host installation.

The engineering build of VALINOR can open ANVIL from a project. Its tab shows a review and **Show workbench** brings the native editor forward. Live editing covers static solids, modal and linear buckling models, nonlinear static solids and structural load-case projects. Other supported inputs can be extracted. Developers can [stage and test the native workbench](integration/valinor/WORKBENCH.md) separately.

Independent CAD, meshing and structural workflows run without the suite host. External solvers and companion applications have their own installation requirements.

| Workflow | Additional requirement |
| --- | --- |
| Import verified CFD pressure and replay WHISPER runs | Install the matching [WHISPER](https://github.com/jcricha007/Whisper) package and its `software/owned-process` package in the ANVIL environment. Keep the original pressure evidence available. |
| Import fitted airframe structures | Provide the HELIX structural STEP and matching component kit. See [installed assembly](structures/anvil/docs/HELIX_INSTALLED_ASSEMBLY.md). |
| Read COREWEAVE studies | Install a compatible `oxcart_coreweave` package. Some joint review actions also require SKYFALL. |
| Save a live model in VALINOR | Use a compatible engineering package. Save a solved assembly and selected review separately through [portable installed studies](structures/anvil/docs/PORTABLE_STUDY.md) with the matching bridge. |
| Use legacy material and design links | Some controls still import SKYFALL compatibility modules. Check the receiving workflow before assuming a material or pressure assignment has transferred. |

For pressure exchange with a sibling WHISPER checkout, install its base package and process manager as shown below. Keep the WHISPER desktop in its own environment because its viewer pins different PyVista and VTK versions.

```powershell
& $python -m pip install -e ".\structures\anvil[test]" -e ..\Whisper\software\owned-process -e ..\Whisper\aero\whisper
& $python -m pytest -q .\structures\anvil\tests\test_pressure_exchange.py .\structures\anvil\tests\test_su2_pressure_scaling.py
```

## Local checks

Use the [installed study checks](structures/anvil/docs/BUILD_PLAN.md#repeatable-local-checks) to exercise the wing reference, independent thermal and vibration studies and optional package integrations.

Run the launcher tests first. The next commands exercise structural benchmarks and real Gmsh volume meshing, including the Vulcan preset. The mesh tests can take several minutes.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -e ".\structures\anvil[test]"
& $python -m pytest -q
$tests = ".\structures\anvil\tests"
& $python -m pytest -q "$tests\test_fitted_verification.py" "$tests\test_fitted_quadratic.py"
$env:ANVIL_GMSH_TEST = "1"
& $python -m pytest -q "$tests\test_solids_meshing.py"
Remove-Item Env:ANVIL_GMSH_TEST
```

The [regression fixtures](structures/anvil/tests/fixtures) include the original mesh and solver records used for replay checks. For example, these tests verify a refined box and a contact study without launching a fresh external solve.

```powershell
& $python -m pytest -q "$tests\test_mesh_refinement.py::test_portable_inspection_csv_stale_mesh_and_cli" "$tests\test_contact_studies.py::test_native_study_replay_export_and_poisson_fields"
```

The wider suite also covers cross-application contracts, live solvers and desktop interaction. Run those modules with their named dependencies and data. Skipped native checks do not qualify a solver installation.

## Source

This extraction uses Project OXCART `24c815a61f5376d144384d239f793e48ee4ef5b1`. Later changes in either repository are independent.

| Component | Original Git tree |
| --- | --- |
| [Application source, workers, branding and CAD](structures/anvil/src) | `ee1d0493f80e13cdb60e39e6433a7e84a4cc4f53` |
| [Examples](structures/anvil/examples) | `7534c1e052adb038843e0299919bef252edc99f2` |
| [Application tests and recorded fixtures](structures/anvil/tests) | `93bb25d158db54e50bcaeea46f207b67f7a4e58a` |

The original SKYFALL host, other applications, personal projects, historical validation reports, research inventories and CI workflows remain outside this release. Historical documentation can reference OXCART paths or commits. This repository generalizes workstation paths and resolves the WSL home directory in the two MOOSE launch scripts.

The original proprietary terms apply. See the [license](LICENSE) and [third-party notices](structures/anvil/THIRD_PARTY_NOTICES.md).
