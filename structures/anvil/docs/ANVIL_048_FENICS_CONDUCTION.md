# ANVIL 048: native FEniCSx steady conduction

Adds a real optional FEniCSx 0.11.0 / PETSc backend for ANVIL's existing
`ThermalCase`, rather than a synthetic response or inventory-only integration.
The host imports no native FEniCSx bindings. A bounded subprocess reads the
validated mesh and boundary conditions, assembles P1 triangle forms in FEniCSx,
solves with PETSc and maps native DOFs back to the exact ANVIL node order.

## Supported scope

- 2D TRI3 meshes, SI units, constant isotropic conductivity and volume source.
- Existing named node/edge prescribed-temperature regions; insulated remaining
  boundaries. Each connected component requires a temperature constraint.
- Temperature, element heat flux, constrained-node heat input, and generated heat.
- Single-rank Linux runtime. No automatic install, network call, or eager probe.
- No convection/radiation, transient/nonlinear conduction, thermal expansion,
  parallel solve, 3D solve, desktop editor integration or CFD/structural coupling.

The native field is independently checked using ANVIL-side TRI3 element gradients,
free-node equilibrium, prescribed temperatures and global heat balance. Runs retain
source, request, logs, native output, checksums and provenance. Reopening does not
require FEniCSx and recalculates the checks; edited native data cannot pass merely
by resealing its checksums. This is integrity/equation validation, not cryptographic
proof of execution against a malicious archive author.

## Use

Use the isolated Linux runtime recorded in `ANVIL_047_CONDA_LINUX64.txt`, or select
an equivalent qualified Python with `--python` / `ANVIL_FENICS_PYTHON`. That
executable must be local to the executing OS. Run ANVIL inside WSL for Linux
FEniCSx; a Windows process cannot invoke a Linux Python path directly.

```sh
export PYTHONPATH=src
python -m anvil solve-fenics-thermal examples/fenics-conduction.json --output runs
python -m anvil inspect-fenics-thermal runs/fenics-conduction-...
ANVIL_FENICS_TEST=1 python -m pytest tests/test_fenics_thermal.py
```

Host API: `solve_fenics_thermal(case, output, python=..., timeout_s=...)` and
`inspect_fenics_thermal(directory)` in `anvil.fenics_thermal`. Missing runtime,
wrong version, failure, timeout and invalid fields fail closed with retained logs.

## Actual native verification, 2026-11-10

`ANVIL_048_NATIVE_RESULTS.json` records four real runs: a 1m square, 0.1m thickness,
conductivity 10 W/m/K, fixed 300/400 K left/right temperatures, insulated top/bottom.
With a 2000 W/m3 source, generated heat is 200 W. Meshes with 25, 81 and 289 nodes
reproduce analytic nodal temperatures to at most 1.88e-12 K. A source-free linear
patch reproduces temperatures to 9.10e-13 K and recovers -1000 W/m2 x heat flux.
These uniform meshes reproduce the quadratic solution at nodes; this is **not**
a claim of exact temperature between nodes or a demonstrated convergence rate.

Native tests also reopen and deliberately tamper/reseal an archive, confirm
rejection, and check material balance. Tests distinguish real native cases from
solver-free audit/CLI tests. General meshes still require application-specific
mesh-convergence evidence. No MOOSE/Kratos integration is claimed.

Validation status: 11 final FEniCSx-focused tests passed, including three real
native process tests; 17 preCICE regressions/native tests passed on the stacked
code. The public `python -m anvil solve-fenics-thermal` example also passed.
The aggregate suite is not claimed green: the isolated Linux runtime lacks
optional Matplotlib (first unrelated failure in `test_archives_documents.py`),
and Windows system Python lacks Pydantic. No unrelated runtime was altered to
satisfy the broad suite. GitHub's ANVIL workflow is manual-only.

Independent review follow-up: free-node residuals now use row-local backward
error without an absolute physical-load floor, so tiny conductivities or a
separate stiff/slender component cannot hide a wrong free temperature. Numeric
underflow/overflow fails closed. Archive revalidation allows bounded floating-point
roundoff (relative 1e-9 / absolute 1e-10) while recomputing all acceptance checks.
Final FEniCSx suite after these fixes: **15 passed**, including four native tests.
