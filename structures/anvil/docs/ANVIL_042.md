# ANVIL 042: physical harmonic spatial export

Export a replay-checked harmonic archive as a quadratic-tetrahedral VTU for
ParaView or another compatible VTK viewer. The chosen frequency is a zero-based
index into the archived frequency grid; phase is one common forcing phase in
radians under the peak convention `real(F exp(+i omega t))`.

```powershell
python -m anvil export-harmonic-vtu HARMONIC_ARCHIVE --output response.vtu --frequency-index 0 --phase-rad 1.5707963267948966
```

The mesh remains undeformed. Point fields contain physical displacement in m,
velocity in m/s and acceleration in m/s² at the selected phase, plus their
vector magnitudes at that same phase. To visualize deformation, warp the mesh by
`displacement_m` in the external viewer. Any display scale is a visual choice,
not a change to the exported physical amplitudes.

Do not interpret the common-phase magnitude as a cycle maximum or deform the
mesh by independent component peak amplitudes: components generally reach their
peaks at different phases. No stress or von Mises field is claimed. This is
modal reconstruction from a checked native eigenbasis, not a native harmonic
solve, modal convergence proof or continuous-frequency resonance bound.

Field metadata retains frequency, phase, request/eigen identity, executable
hash and the explicit `native_harmonic_executed = 0` flag. The entire embedded
eigen archive is replayed before export. Stale snapshots, corrupt evidence,
invalid indices/phases, existing outputs and paths within the archive are
refused. Output is staged then exclusively published, so a concurrent file is
preserved. Filesystems without same-directory hard-link support fail closed.

Python APIs: `anvil.harmonic_fields.harmonic_grid` and
`anvil.harmonic_fields.export_harmonic_vtu`; both accept the archive directory,
`frequency_index`, `phase_rad` and optional `expected_report` review snapshot.

Requires ANVIL's pinned viewer extra (PyVista 0.49.1 / VTK 9.7.1). Automated tests
check physical phases, native-fixture replay, VTU values/topology/identity,
invalid selection and exclusive output protection. Rendering in an external
viewer remains a separate manual visual check.
