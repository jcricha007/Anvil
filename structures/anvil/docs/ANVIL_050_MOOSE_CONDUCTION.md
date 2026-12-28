# ANVIL 050: bounded native MOOSE conduction

This integration runs the real INL MOOSE executable. It supports a uniform 1D
linear finite-element bar with constant positive conductivity and cross-sectional
area, nonnegative uniform volumetric heat generation, and prescribed temperatures
at both ends. Units are metres, kelvin, watts. The generated Diffusion/BodyForce
system divides the constant-coefficient equation by conductivity; area cancels
from temperature but enters recovered nodal heat reactions. It is not a general
MOOSE model editor or a structural, transient, nonlinear or multidimensional
multiphysics integration.

## Persistent installation on 4EvergreenJCR

Ubuntu-24.04 WSL hosts the separate environment:
`$HOME/anvil-multiphysics/moose-runtime` (6.4 GB at installation).
The existing FEniCS/preCICE runtime was not modified. Installed through the official
INL package channel and conda-forge using the existing micromamba helper:

```
micromamba create -y -p $HOME/anvil-multiphysics/moose-runtime \
  -c https://conda.software.inl.gov/public -c conda-forge moose=2026.10.30
```

Package version: 2026.10.30, mpich build. `bin/moose-opt` links to `combined-opt`.
The executable reports `Application Version: snapshot-20-10-27-58039-ged2a20bfc7`.
The runner requires this exact application version, and records the executable's
SHA-256 in every run. Package version is not substituted for application version.
Upstream: https://github.com/idaholab/moose, LGPL-2.1.

## Repeatable Windows command

From this ANVIL checkout:

```powershell
.\scripts\Run-MooseConduction.ps1
.\scripts\Run-MooseConduction.ps1 -Request .\examples\moose-conduction.json
```

The launcher translates Windows paths into WSL without shell interpolation,
uses the already installed ANVIL Python dependencies, and invokes the separate
MOOSE binary. Parameters permit different WSL distribution, host Python, solver,
output directory and timeout. Output must be a Linux/WSL path. No PATH or system
configuration changes are needed. Keep this checkout available for subsequent
runs. The launcher reports failure using a nonzero PowerShell failure.

Linux/API equivalents:

```
PYTHONPATH=src $HOME/anvil-multiphysics/runtime/bin/python -m anvil.cli \
  solve-moose-conduction examples/moose-conduction.json \
  --executable $HOME/anvil-multiphysics/moose-runtime/bin/moose-opt \
  --output $HOME/anvil-multiphysics/acceptance-050
python -m anvil.cli inspect-moose-conduction /path/to/run
```

`solve_moose_conduction(MooseConduction(...), output, executable=...)` returns
(run directory, report). `inspect_moose_conduction(directory)` replays checks
without MOOSE. `ANVIL_MOOSE_EXECUTABLE` is an alternative to `--executable`.

## Checks and scope

A run preserves request, generated input, executable hash/version, stdout/stderr,
MOOSE nodal CSV, automatic checkpoint artifacts, recovered results and inventory.
Execution uses no shell, one thread and one directly launched MPI rank, a bounded
1–600 second timeout and existing ANVIL output-size limits. Fresh unique run
folders prevent stale-result reuse. Version mismatch, native exit failure,
missing convergence message, malformed fields and failed audits produce a failed
archive rather than a passing result.

Inspection verifies checksums, safe paths, request/deck consistency and native
completion evidence before recomputing discrete free-node equilibrium, boundary
temperatures, total heat balance, the exact constant-source nodal solution,
element heat flux and end heat reactions. Relative acceptance tolerance is 1e-8.
Hashes are consistency checks, not signatures proving archive authenticity.

For constant generation, the exact temperature is quadratic. Linear FE nodal
values are exact for this uniform 1D problem, while the interpolated field and
piecewise constant heat flux are not exact throughout elements. This is bounded
analytical qualification, not evidence of general mesh independence.

## Verification

Native tests cover unequal endpoint temperatures with generation, reversed
zero-generation heat flow, and an equal-temperature internally heated bar with
changed length, area and conductivity. Each runs MOOSE and checks solver-free
replay plus rejection of a modified result. Unit tests reject malformed fields,
unsupported/invalid requests, nonfinite values, missing executable and invalid
timeout, and verify CLI registration.

```
ANVIL_MOOSE_EXECUTABLE=/path/to/moose-opt python -m pytest tests/test_moose_conduction.py
```

Native cases are explicitly skipped when the runtime variable is absent.
No runtime binaries are committed. No PR is merged by this workflow.

Observed on 2026-11-10: MOOSE and adjacent FEniCS/preCICE tests passed
(56 passed, 7 skipped), including all three real MOOSE cases. The default Windows
PowerShell launcher also completed a native solve. Default-case nodal analytical
error was zero; equilibrium relative error was 2.79e-17 and heat-balance relative
error 2.17e-15. The full ANVIL suite was attempted but stopped at an unrelated
archive plotting test because this WSL Python lacks optional matplotlib
(5 passed, 32 skipped before that failure). Windows system Python lacks pydantic; rerunning host-only tests in the existing
Windows ANVIL dependency environment passed (20 passed, 3 native-only skipped).
These limits are not represented as a full-suite pass.
