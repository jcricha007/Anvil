# Curved and joined airframe shells

The airframe-shell tool authors an actual quadratic curved skin, a longitudinal
spar, a transverse end rib, or all three. Named patches carry their own isotropic
material, thickness and pressure. Connections use the same original mesh node
IDs along complete three-node edges. There are no proximity ties or implicit
contact connections. The cylinder width is arc length; radius zero selects a
flat reference skin. A common Cartesian frame rotates the geometry and its
explicit directors, while the tip force is entered in global coordinates.

`AirframeShellCase` is a separate SI contract from the planar shell panel. It
checks patch coverage, shared-edge topology, declared joint node sets, smooth
director continuity, element orientation, surface Jacobians, and the actual
curved/thick C3D20 expansion. Each element has eight explicit directors and one
patch assignment. Generic case JSON supports authored conforming S8 meshes;
the form provides the four bounded cylinder/skin/rib/spar configurations.

The modal dialog keeps incomplete text in the `airframe_shell` tool document.
Preview distinguishes patch names and shared joint nodes. Solve and archive
review run in a cancelable worker, and a changed or canceled draft cannot receive
a completed result. Reviewed evidence does not replace the draft. Draft saves
are atomic, and imports are validated before fields change. These studies do
not replace the application's active solid mesh, analysis or solver state.

## Native execution and independent replay

The adapter requires CalculiX 2.23 and explicitly selects **SPOOLES**. Native
execution, solver identity and completion are retained, together with the exact
request/deck, original node fields, expanded geometry/displacements/forces,
and 27 unaveraged stress/strain/energy points per S8 element. A successful exit
or `Job finished` alone cannot pass a run. The report binds the SPOOLES selection,
and replay confirms it in both deck and native log.

The supplied Windows 2.23 PaStiX build completed a skin/end-rib case while its
free-node force residual was approximately 0.506 and energy/work residual was
0.426. Setting `PASTIX_MIXED_PRECISION=0` did not change that build's
`IPARM_MIXED=1` behavior. The same input with explicit SPOOLES passed the
unchanged physical checks. A deterministic archive-tampering test also proves
that retained completion text and recomputed file hashes cannot waive failed
physics; the test does not depend on reproducing the PaStiX instability.

Replay independently verifies:

- Curved C3D20 coordinates from the authored S8 midsurface, directors and patch
  thickness, plus exact sharing of expanded IDs within each smooth director
  group. Coincident duplicate expanded nodes are rejected.
- Displacement gradients at all 27 points, isotropic constitutive response for
  the assigned patch, stress-integrated nodal forces, original/expanded field
  correspondence, force and moment balance, and strain-energy/external-work
  consistency.
- The seven-degree-of-freedom CalculiX joint kinematics: one shared translation,
  rotation and uniform dilation at every knot. A hinged rotation cannot hide
  behind matching original-node translations. Fully clamped nodes permit
  thickness dilation but zero rotation, including smooth single-director nodes.
- Small displacement/span and principal strain (each at most 0.01), and upper
  rounding bounds of joint rotation and local skew-displacement-gradient
  rotation at every integration point (at most 0.01 radians).

Residual limits remain **2e-4**. Componentwise FRD/DAT print intervals are
propagated and reported separately. CalculiX's ASCII FRD writer casts geometry
to `float` before `%12.5E`; geometry comparison therefore includes its half-ULP
conversion interval as well as the decimal print interval. Physical integration
uses the exact authored coordinates. Oblique rotation tests exercise this
previously hidden output-format detail.

Archive review rejects symbolic links and Windows reparse points through the
complete raw absolute ancestry before resolving paths. It checks bounded,
regular files, relative member names, hashes,
the request digest, exact regenerated deck and every physical result. Corrupted
geometry, fields or derived JSON remain rejected even after inventory rehashing.
Cancellation or failure retains a failed report and never promotes the result.

## Reproduce validation

```powershell
$env:PYTHONPATH = 'structures/anvil/src'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:ANVIL_AIRFRAME_NATIVE_TEST = '1'
$env:ANVIL_CALCULIX_EXECUTABLE = 'C:/path/to/ccx_static.exe'
python -m pytest structures/anvil/tests/test_airframe_shells.py structures/anvil/tests/test_airframe_shell_joints.py
python structures/anvil/scripts/validate_airframe_shells.py --calculix C:/path/to/ccx_static.exe --output runs/airframe-acceptance
python -m anvil.airframe_shell_native --draft structures/anvil/examples/airframe-shell-draft.json --calculix C:/path/to/ccx_static.exe --output runs
python -m anvil.airframe_shell_native --inspect runs/airframe_shell-RETAINED_RUN
```

The native acceptance script retains every request, native run and replay plus
`acceptance.json`. Cases include an analytical curved axial membrane sequence,
a joined T-section axial reference, curved pressure and joined T-section bending
refinement, all three joined configurations, mixed patch materials/thicknesses,
and oblique translated rotations of joined curved surfaces. Rotation comparisons
include full stress tensors, displacement vectors and energy.

The curved axial reference reached 1.08e-5 relative displacement error at eight
elements across a two-radian cylinder sector. Curved pressure energy changed
0.88% from 8-by-8 to 16-by-16 elements. Joined T-section bending energy changed
2.06% from 8 to 16 axial elements; its load-weighted tip displacement differs
5.72% from the Euler–Bernoulli thin-wall reference because the shell model also
retains local plate and shear response. That comparison is an asymptotic sanity
check, not an exact solution or a claim of full mesh convergence. These mesh
reference limits are separate from the stricter per-run physical replay gates.

## Scope

Supported: connected, conforming, orientable S8 surfaces, zero section offset,
constant thickness within each named patch, isotropic elastic materials, static
small-strain response, fully fixed supports, global nodal forces and consistently
integrated midsurface pressure. The bounded author limits are 20,000 original
nodes, 5,000 elements and 32 patches. Shared nodes with distinct directors model
ideal rigid shell connections. Their physical overlap is the CalculiX knot
idealization, not a modeled weld, adhesive or fastener.

Unsupported: nonconforming meshes, point-only contacts, inferred ties, reversed
or nearly coincident distinct directors, collinear thickness-step knots, section
offsets, contact, joint strength, buckling, plasticity, fatigue, composites,
transients, large-rotation analysis and aircraft qualification. The generic mesh
contract does not discover geometric intersections or collisions. Only declared
common-node edges connect patches. Rotation gates sample every integration
point and joint; they are not a nonlinear shell analysis.

Primary implementation references:

- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf), section 6.2.14
  (S8 expansion, normal grouping and seven-DOF knots), `*NORMAL`,
  `*SHELL SECTION`, `*STATIC` and native print requests.
- [CalculiX FRD writer](https://github.com/Dhondtguido/CalculiX/blob/master/src/frd.c),
  ASCII coordinate float conversion and C3D20 connectivity ordering.
