# ANVIL 044: portable harmonic cycle animation

Export one full steady harmonic cycle at a selected archived frequency:

    python -m anvil export-harmonic-cycle PATH_TO_HARMONIC_RUN --output cycle.pvd --frequency-index 0 --intervals 32

Open cycle.pvd in ParaView and press Play. The collection contains 33 common-phase
frames from t=0 through t=1/f (the endpoint intentionally repeats the cycle).
Each frame carries physical SI displacement, velocity, acceleration, phase,
frequency, physical time and checked source provenance on the undeformed mesh.
Warp by displacement with an explicitly chosen visual scale if desired; scale
does not change the stored physical fields. Copy the PVD and its uniquely named
sibling harmonic-frames directory together. References are relative.

This is periodic reconstruction, not transient time integration or a fresh
native harmonic solution. A frequency sweep is not represented as time.
No stress, fatigue, FSI or modal/frequency convergence claim is introduced.
The exact local cycle envelopes from 043 are deliberately not animation frames.

## Resource and publication safety

Evidence is replayed once before frame generation. Exports are bounded to
4-120 intervals, 2 million node-frames and 512 MiB of VTU output. A new PVD is
published exclusively only after all frames have been written. Existing outputs
and concurrent writers are preserved; unsuccessful exports remove their own
frames and leave no published collection. The immutable source archive cannot
be used as the output destination.

## Validation

Tests read every frame and check physical phases/times, field values and source
mesh. The actual VTK/PyVista PVD reader selects an intermediate time successfully.
Additional tests cover single evidence replay, stale/corrupt inputs, invalid
indices/intervals, budgets, CLI routing, concurrent publication and cleanup.
Live ParaView GUI acceptance is separate and has not been claimed.

## Screenshot resource assessment

The supplied ecosystem screenshot is useful as a capability map, not a claim
that every named package is installed or integrated.

- Gmsh already supplies ANVIL meshes. Keep it as the primary geometry/mesh route.
  SALOME/SMESH is a future interoperability candidate requiring element ordering,
  boundary/region identity and round-trip benchmarks.
- ParaView is directly served by ANVIL's existing VTU and this new PVD export.
  The file reader is tested without making ParaView a required dependency.
- preCICE currently has a bounded algebraic protocol benchmark in ANVIL, not
  production structural-fluid coupling. Real FE/CFD participants still require
  interface force/moment conservation, work consistency, checkpoint/restart,
  convergence, timestep and mesh studies.
- OpenFOAM, SU2 and Code_Saturne belong primarily to WHISPER's CFD investigation.
  blockMesh and snappyHexMesh are OpenFOAM-specific preparation candidates,
  not alternatives silently enabled in ANVIL's quadratic-solid workflow.
- MOOSE, Kratos and FEniCSx are possible advanced multiphysics research frameworks.
  No adapter, dependency, source or binary is introduced here. Any adoption
  needs a concrete unsolved problem, supported Windows execution, licensing,
  reproducible analytical benchmarks and independent validation first.

The practical next step delivered here is usable postprocessing of ANVIL's
already checked dynamics, rather than a wrapper claiming unqualified new physics.

## Recorded Windows validation (2026-11-09)

The combined 043/044 focused suite passed 42 tests. A fresh CalculiX 2.23
eigenanalysis was used to create a new checked harmonic archive, then an envelope
VTU and nine-frame PVD cycle were exported. VTK read all nine physical times;
no sampled displacement magnitude exceeded the exact envelope (relative excess
0.0). This is fresh native eigenbasis evidence plus reconstruction, not a
native harmonic solve. The ParaView application itself was not launched.
