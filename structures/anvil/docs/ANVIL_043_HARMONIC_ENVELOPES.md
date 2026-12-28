# ANVIL 043: exact harmonic cycle envelopes

This extension builds on the checked harmonic reconstruction in 040-042. It
does not run a native harmonic solver or change the underlying modal physics.

## Capability

For every node at one archived frequency, the peak complex displacement,
velocity and acceleration phasors define an ellipse in three-dimensional space.
ANVIL computes its exact maximum and minimum vector magnitude, RMS magnitude,
component amplitudes, and one maximizing forcing phase using a scaled SVD.
This avoids the incorrect assumption that all component amplitudes occur
simultaneously. A circular trajectory has constant magnitude; a zero trajectory
has no meaningful phase. Both are explicitly marked phase_unique=0 and use
phase zero for their representative vector.

The exported envelope is **not a simultaneous deformation state**. Each node
has its own local peak phase, and the representative peak vectors must not be
used for stress, strain, energy, or a physically simultaneous mesh deformation.
Use the existing common-phase VTU for those kinematic displays. Phase uniqueness
uses a relative singular-value gap of 1e-12; nearly circular trajectories are
reported as nonunique within this numerical tolerance.

    python -m anvil export-harmonic-envelope-vtu PATH_TO_HARMONIC_RUN --output envelope.vtu --frequency-index 0

The new VTU must be outside the immutable run and must not already exist.
Native eigen evidence is replayed and checked before export. Coordinates remain
the undeformed C3D10 reference mesh, SI units are in field names, and request,
eigenarchive, executable and provenance identifiers remain in field metadata.
ParaView can read the VTU; this increment does not install or launch ParaView.

## Validation and limits

Tests cover linear/circular/zero analytical trajectories, randomized comparison
against 20,001 physical phases, phase-shift invariance, very large/small scaling,
unrepresentable output rejection, checked archive replay, VTU round trips, CLI,
corrupted/stale evidence and overwrite/archive boundary guards.

The exact envelope applies only to the selected reconstructed frequency and
retained modal basis. It does not qualify modal convergence, mesh independence,
frequency-grid peak capture, stresses, fatigue, nonlinear response, or native
harmonic agreement. No new solver dependency is introduced.
