# Direct Vulcan CAD meshing

Validated December 8, 2026 on Windows with Gmsh 4.15.2, OpenCASCADE 7.9.3,
PyCCX 0.2.0 and CalculiX 2.23. The bundled STEP is unchanged:
`1219d169b0fa1e384f1a231692b60c99073a0d55bf17ae4d5cba7ee5c0c347cf`.

## Corrections

- STEP is converted directly from its declared units to metres by the reader.
  The former millimetre import followed by dilation invalidated a trimmed wire
  on Vulcan face 3. BREP selected units and IGES normalization are unchanged.
- Independent adaptive CAD volume integration can refine through four bounded
  tolerances. It still requires two successive error estimates and relative
  volume agreement at or below 1e-5. Invalid shapes remain rejected.
- The Thin features profile matches subdivisions on narrow periodic bands and
  their seams, adds local refinement and uses HXT tetrahedralization when those
  bands are present. Source geometry is not healed or simplified implicitly.
  The bundled Vulcan preset now selects this profile.
- Surface load integration gathers each face's six nodes rather than converting
  every mesh node for every face. Pressure-only deck generation avoids unused
  traction integration; CalculiX still receives its native pressure loads.
- Meshes with refined periodic bands explicitly select the existing native
  displacement rounding-interval verifier. The acceptance threshold remains
  2e-4; raw discrepancies and propagated print-rounding bounds remain visible.

## Native evidence

| Bulk target | Nodes | C3D10 elements | Integrated volume error |
|---|---:|---:|---:|
| 25 mm | 138,651 | 74,851 | 0.4154% |
| 40 mm | 123,016 | 66,365 | 1.4790% |

Both are below the existing 2% volume criterion and existing node/element caps.
The 25 mm mesh is close to the element budget; finer settings can still be refused.
CAD adaptive volume is 0.0310380344692 m3. The native regression uses 40 mm
to allow platform variation while retaining all geometry and volume checks.

A fresh 25 mm CalculiX fixture applied 1000 Pa uniformly to the full exterior,
with E=70 GPa, nu=0.33 and 1,965 nodes clamped in the central region
(0.70 <= x <= 0.85 m and abs(y) <= 0.08 m). All eleven acceptance checks passed,
including independent archive replay. Maximum displacement was 4.07472e-9 m.
The raw kinematic discrepancy was about 1.45e-2; excess after propagation of the
native printed-displacement intervals was 2.10e-7, below the unchanged 2e-4 limit.

This is a filled isotropic body under uniform exterior pressure, not a CFD
aircraft load or an aircraft strength/convergence qualification. Shells, internal
structure, realistic restraints and aircraft CFD remain separate milestones.

Evidence directories on the validation PC:

- `C:/workspace/anvil-vulcan-direct-thin4`
- `C:/workspace/anvil-vulcan-direct-40mm`
- `C:/workspace/anvil-vulcan-direct-static3`

The real Qt SKYFALL native-workspace capture/restore also preserved the complete
138,651-node case, 1,965 restraints, material, Thin features profile and original
STEP identity (`C:/workspace/anvil-vulcan-reopen`). It does not automatically
replay results during restore. The final CAD/pressure transfer selection passed
33 tests; separate interchange/solid/preset checks passed 37 with two optional
native checks skipped. These counts are not a full-suite certification.

`test_cad_volume.py` and `test_solids_meshing.py` cover import units, invalid or
nonconverging volume evidence, curved geometry, assembly refusal and direct
Vulcan meshing. The dedicated native CAD workflow runs those tests on Linux.
The earlier WHISPER-to-ANVIL patch acceptance remains documented in
[the handoff report](SKYFALL_WHISPER_HANDOFF.md).
