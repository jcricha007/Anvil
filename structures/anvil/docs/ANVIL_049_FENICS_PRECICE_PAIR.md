# ANVIL 049: real preCICE / FEniCSx thermal participant pair

This adds an actual two-PDE-participant coupling benchmark, not another algebraic
surrogate. Each independent process uses FEniCSx 0.11.0 and PETSc to assemble and
solve a steady conduction finite-element problem at every preCICE 3.4.0 implicit
iteration. Both interface temperature and heat flux are exchanged, and preCICE
checkpoint/rollback and accepted-window evidence are retained.

## Exact scope

Two adjacent 1D rods with unit cross-sectional area, constant conductivities,
fixed outer temperatures and a matching one-point interface. The left participant
has interface Dirichlet temperature and writes +x heat flux. The right participant
applies that flux as inward heat on its left boundary and writes temperature.
A left/right conductance ratio of 0.05..0.8 bounds the unrelaxed iteration.

This is a reusable CLI/API qualification reference with configurable lengths,
conductivities, endpoint temperatures, cell counts and windows. It is **not** a
general application coupling editor, transient heat solve, 2D/3D nonmatching
surface adapter, CFD/structural FSI, aeroelastic or supersonic qualification.
Pseudo-time windows repeat independent steady solves: there is no unimplemented
transient state hidden behind checkpoint handling. MOOSE and Kratos remain outside
this integration, and REDPOINT has no new runtime consumer in this PR.

## Run

Use the isolated Linux runtime from 047 containing both qualified solvers. ANVIL
itself can live in the checkout; set `PYTHONPATH=src`. Do not pass Linux executable
paths to a native Windows Python; execute these commands inside WSL/Linux.

```sh
python -m anvil acceptance-fenics-coupling --request examples/fenics-coupling.json --output runs
python -m anvil inspect-fenics-coupling runs/fenics-precice-...
ANVIL_FENICS_PRECICE_TEST=1 python -m pytest tests/test_fenics_coupling.py
```

Host API: `run_thermal_pair(request, output, python=..., timeout_s=...)` and
`inspect_thermal_pair(directory)` in `anvil.fenics_coupling`. `--python` or
`ANVIL_FENICS_PYTHON` selects a native local runtime, without automatic installs.
Missing/wrong runtime or participant failure fails closed, terminates its peer,
and retains both logs. Processes and output size/time are bounded.

Archive inspection needs no FEniCSx/preCICE. It verifies request/config/source
bindings and bounded safe paths, re-evaluates every native nodal temperature
against the analytic piecewise-linear solution, checks both fluxes and interface
continuity, and rejects missing accepted windows, rollback or finalization.
Checksums protect integrity, not authenticity against a malicious archive author.

## Actual acceptance, 2026-11-10

`ANVIL_049_NATIVE_RESULTS.json` records a real default CLI execution and solver-free
reopening. With 300 K / 400 K outer temperatures, 1m domains and 10/20 W/m/K
conductivities, interface temperature is 366.6666666667 K and +x heat flux is
-666.6666666667 W/m2. All three accepted windows pass. Maximum relative field,
flux or interface check error is 3.641e-12 against the 2e-7 gate.

Ten focused tests pass, including **three actual paired native runs**:
- 4 cells per domain, default heat direction;
- 12 cells per domain, reversed heat direction;
- 128 cells, 0.01m domains, 0.8 conductance ratio and a 1K difference at 9999/10000K.

Tests also reopen native archives and reject changed/resealed fields. The default
public CLI run is a fourth real paired run. The prior aggregate-suite dependency
limits from 048 remain; no full-suite or automatic-CI pass is claimed.

Final stacked regression check: **42 passed** across the preCICE protocol,
FEniCSx conduction and coupled-PDE suites with all native opt-in flags enabled.
The default pair retained 40 native FEM solves, 37 implicit rollbacks and three
accepted windows per participant. Both participants finalized successfully.
