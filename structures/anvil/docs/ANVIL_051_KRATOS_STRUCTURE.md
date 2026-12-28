# ANVIL 051: native Windows Kratos plane-stress backend

This product includes Kratos Multi-Physics technology.
This product includes Kratos Structural Mechanics technology.

ANVIL now runs actual Kratos 10.4.4 structural solves using its existing
`AnalysisCase` and `AnalysisResult` contracts. The default solver is unchanged.
Core, StructuralMechanics and LinearSolvers wheels are pinned together. No Kratos
bindings are imported into the host process; each solve runs a bounded worker.

## Qualified scope

- Small-displacement, linear isotropic **2D plane stress**, TRI3 elements, uniform
  material/thickness, zero prescribed displacement and applied nodal forces.
- Native `SmallDisplacementElement2D3N` and `LinearElasticPlaneStress2DLaw`.
- Native displacement, reactions and integration-point strain/stress are retained.
- Independent element kinematics, constitutive response, local equilibrium,
  reaction recovery, supports, global force/moment balance and energy checks.
- Existing normal solve, project solve, backend service and study selection.
- Native archive replay plus standard ANVIL result exports/inspection.
- Skyline runtime budget: at most 2000 nodes/4000 triangles; 1..600 second timeout.

Not nonlinear, dynamic, shell, contact, 3D solid, general Kratos multiphysics,
CFD/FSI, or a new desktop backend-selection UI. Mesh-convergence remains the
user's modeling responsibility. The inventory must not imply framework-wide
integration from this bounded structural backend.

## Persistent Windows installation

Verified native Windows CPython 3.12 wheels installed from PyPI into:

`C:\Users\YourName\anvil-runtimes\kratos-10.4.4`

Core and application package version: 10.4.4. Actual loaded kernel reports
`10.4."4"--0-Release-x86_64`. The metadata and loaded kernel are both checked.
`ANVIL_051_WINDOWS_REQUIREMENTS.txt` records installed versions. No existing
Python or preCICE/FEniCSx/MOOSE environment was replaced.

To recreate an isolated Windows environment:

```powershell
py -3.12 -m venv "$env:USERPROFILE\anvil-runtimes\kratos-10.4.4"
& "$env:USERPROFILE\anvil-runtimes\kratos-10.4.4\Scripts\python.exe" -m pip install KratosMultiphysics==10.4.4 KratosStructuralMechanicsApplication==10.4.4 'numpy>=1.26,<3' 'pydantic>=2.9,<3' 'pytest>=8,<9'
```

Use the repeatable launcher in the checkout, without changing execution policy:

```powershell
.\scripts\Run-Kratos.ps1 -AnvilArguments @('solve','examples/tension.json','--backend','kratos','--output','runs')
```

A tested local convenience launcher also exists at
`C:\Users\YourName\anvil-runtimes\ANVIL-Kratos.cmd`. It currently targets the persistent
ANVIL-V2-051 worktree. Retarget it after moving/removing that checkout.

Alternatively run ANVIL normally with `--backend kratos --executable <python.exe>`,
or set `ANVIL_KRATOS_PYTHON`. `--executable` means the native Python interpreter for
Kratos, not a separate Kratos solver executable. An unconfigured host uses its
current Python and fails clearly if qualified packages are absent.

```text
python -m anvil solve examples/tension.json --backend kratos --output runs
python -m anvil inspect-kratos-run runs/kratos-structure-...
```

Host API: `solve_case(case, backend='kratos')` or `KratosBackend(python=...,
timeout_s=..., diagnostics_root=...)`. `run_kratos` returns the native archive,
typed result and audit report. Archive integrity is not cryptographic authenticity
against an author who forges all files; no such guarantee is claimed.

## Verification

Native Windows tests cover tension, compression, cantilever, zero applied load,
fully constrained load, rigid coordinate rotation, duplicate-load accumulation,
standard result export/reopening and deliberate native-field tampering. Unit tests
exercise independent analytic fields, tiny stiffness, failed metadata/fields,
budget limits and lazy CLI selection. Public solve CLI and persistent `.cmd`
launcher both solved `examples/tension.json` successfully.

The example gives peak displacement 1.4316794762e-6 m and 200000 Pa von Mises
stress. Native audit relative errors are below 1e-13. This is an exact constant
stress benchmark, not a general cantilever continuum-accuracy claim.

The aggregate suite still requires optional packages outside these isolated
runtimes. Its known Matplotlib dependency blocker is disclosed in 048/050;
focused/native passes are not a full-suite or automatic-CI pass.

Final verification after stacking on MOOSE 050: 18 Kratos-focused tests pass,
including genuine native solves and a three-level mesh study. The existing study
backend suite also passes its applicable tests (combined 32 passed, 6 skipped).
Both persistent Windows launchers (`.cmd` and repository PowerShell script) ran
real example solves. `ANVIL_051_NATIVE_RESULTS.json` records the retained native
archive's checked output and measured error metrics. Inventory status remains
**partial** for Kratos, MOOSE, FEniCSx and preCICE, with the exact qualified scope.

Final combined Windows regression (including inventory and adjacent framework
host tests): **86 passed, 16 skipped**. Skipped tests require their separate native
runtime/opt-in; earlier WSL acceptance evidence remains separate.

`scripts/Run-Multiphysics.ps1` provides repeatable Windows entry to the persistent
WSL preCICE/FEniCSx runtime. It resolves the checkout and WSL home explicitly,
passes arguments without constructing a shell command, and changes no global
PATH or execution policy. This launcher completed an actual two-participant
thermal solve with the same 3.64e-12 maximum relative check error. For example:

```powershell
.\scripts\Run-Multiphysics.ps1 -AnvilArguments @('acceptance-fenics-coupling','--output','runs')
```

Use the separate `Run-MooseConduction.ps1` launcher for MOOSE. Native Kratos uses
`Run-Kratos.ps1`; the environments are not combined or upgraded implicitly.
