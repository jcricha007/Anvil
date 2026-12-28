# Verifying installed HELIX assemblies

Start with [a solved STEP kit](HELIX_INSTALLED_ASSEMBLY.md). ANVIL checks the
captured inputs and reconstructs the loads, stiffness, stress and equilibrium
before using a retained result. This procedure checks numerical behavior.
Physical validation still requires representative measurements, as-built
properties, restraints and loading.

## In the 3D workbench

1. Select **More → Loads and CFD → HELIX installed assembly → Reopen** and
   select the solved study folder. **Mesh mean ratio** colors the elements
   by shape. A regular tetrahedron scores 1. The score approaches 0 for
   degenerate elements. Inspect thin members with transparent skins disabled.
2. Choose **Verify → Mesh, loads and energy**. Review the original support,
   density and card overrides. The report compares fitted STEP mass and
   centroid with the mesh, checks internal faces and reconstructs stresses
   and energy using cross products of opposite-face edges. The response must
   reproduce the work of the gradually applied loads. A face shared by
   three or more cells, equal winding at an interface, nonpositive Jacobian,
   or a body connected only through an edge or point fails verification.
3. **Compare mesh** uses a second solved study. The reviewed STEP, case,
   pressure evidence, supports and non-mesh settings must match. Lower
   global or local targets must increase the total cell count. ANVIL
   flags members that gained none. A change from C3D4 to C3D10 requires
   [identical parent tetrahedra](HELIX_QUADRATIC_REFINEMENT.md). Check both the location and value of the
   peak and the displacement at each shared coarse peak node. A node absent
   within 1 nm on the other mesh is omitted from the fixed-position list.
4. Check local stress on each side of each scheduled hole. The report
   counts element centroids within a sphere of radius three hole diameters,
   records volume and median edge length and shows peak and volume-weighted
   RMS values on the connected members and any backing fitting.
   The radius is a reproducible diagnostic choice. These are neither bearing
   allowables nor proof that the stress field at the hole converges.
5. **Verify → Compare with CalculiX 2.23** needs the local
   `ANVIL_CALCULIX_EXECUTABLE`. This independently assembles C3D4 or C3D10
   stiffnesses within the worker's output limits
   and solves for every node using the same mesh, restraints, forces and
   connector interpolation. Three grounded axial springs on an auxiliary
   node per site reproduce the linear connector energy. The comparison
   reports the field L2 difference relative to ANVIL and the largest
   pointwise error divided by ANVIL's peak. Shared modeling errors can
   remain even when both solvers agree.
6. **Verify → Halve stiffnesses separately** repeats the solve with one
   change at a time. The groups are adhesive modulus, fastener stiffness,
   supplemental seats and elastic modulus of overridden material cards.
   Density, load, member geometry and mesh stay fixed. This factor of two
   is a sensitivity exercise. It does not specify material uncertainty.
   Reopening a study or editing a case clears the displayed verification.

## Mesh series and reproducible reports

Use ANVIL's workbench3d runtime with the matching WHISPER package. Run from
the extracted example folder, with the runtime activated. Give the directories
in coarse-to-fine order and a fresh output name outside the studies.

```powershell
python -m anvil.fitted_verification flight-14mm flight-10mm flight-8mm flight-6p8mm --benchmark --fixed-seats --output series.json
python -m anvil.fitted_verification flight-14mm --calculix --benchmark --sensitivity --alternative-supports supports.json --output comparison.json
```

The first command repeats the later meshes with the original supplemental
seat samples in aircraft coordinates. The normal distance and interpolation
checks still apply. The second also runs the existing quadratic CalculiX
solver on the exact bending benchmark. Optional `--alternative-pressure`
takes an independently accepted WHISPER source. It holds the structural
mesh and supports fixed, verifies and remaps the replacement evidence, and
solves the resulting different load case. Confirm the physical conditions
before attributing a difference to CFD resolution. This trial is separate
from the structural mesh series.

A supports file is a JSON array of objects with `part` and optional paired
`centre_mm` (three installed coordinates) and `radius_mm`. Only nodes within
each sphere are fixed. A whole-body restraint omits both fields. Confirm
the trial models the fixture you intend to study. A ground restraint
cannot establish a trimmed free-flight configuration.

For a single monitored dimensional Euler wall with matched opposing
pressure, the verification also reconstructs vertex-weighted loads and
compares them to the final SU2 history at its reference origin. The
structural mapper integrates the linear pressure field over each triangle.
The net forces agree. Moments can differ slightly because of the two
integration rules. Other formats are reported as unavailable for this
secondary comparison. The WHISPER source checks still apply.

## Worked WILLOW case

These are four replays of the 59-member example in the
[installed assembly guide](HELIX_INSTALLED_ASSEMBLY.md#worked-willow-verification).
The aerodynamic field stayed fixed. Gravity and acceleration use the actual
mesh mass at each level. Frame.03 was fixed throughout. The 12 supplemental
seats are assumed. All 52 example cards and the elastic overrides for the
seven density-only cards require review.

| Target | Nodes | Cells | Reaction Z (N) | Right tip (mm) | Left tip (mm) | Peak von Mises (MPa) | Peak part | Work (J) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| 14 mm | 136352 | 377237 | -463.750 | 0.6559 | 0.5591 | 85.05 | Right wing skin | 0.05258 |
| 10 mm | 169427 | 479357 | -463.462 | 0.8962 | 0.7147 | 48.56 | Fuselage skin | 0.06645 |
| 8 mm | 204169 | 589379 | -463.255 | 1.1320 | 0.8500 | 50.98 | Right wing skin | 0.07999 |
| 6.8 mm | 242526 | 712238 | -463.087 | 1.3281 | 0.9495 | 69.94 | Fuselage skin | 0.09073 |

The tip values are displacement magnitudes at the same nodes on both wings
at X 1415.882, Y ±680, Z 40.132 mm. The final step moved the global maximum
stress by 173.1 mm to a different member. Relative to the finer level,
movement changed 14.8%, stress 27.1% and total strain energy 11.8%. The
right wing skin near its first root bore also changed from 50.98 to
62.89 MPa and the fuselage near the first left bore from 49.76 to 69.94 MPa.
The local changes persist at common physical locations.

The 6.8 mm case has 22.0869 kg of meshed structure against 22.1327 kg in
the CAD solids, with a centroid offset of 0.0375 mm. These totals exclude
separate equipment, fasteners and adhesive. All four energy discrepancies
were below 1.3e-8 relative to external work. The largest individual member
force residual was below 3.1e-6 N. CalculiX and ANVIL agreed within 1.2e-7
in relative L2 norm for both displacement and von Mises stress on the
coarsest and finest meshes.

### Why interpretation still needs work

- On the finest mesh, 57.8% of right wing skin volume was in elements whose
  vertices all lie on the part boundary. The right wing web had no interior
  nodes. These counts flag sparse depth resolution. They do not measure a
  uniform number of element layers. The worst shape score across the series
  was 4.57e-6, on the 8 mm right control surface, away from its global peak.
- Holding all supplemental seat samples at their original coordinates gave
  1.32885 mm at the finest level. Replacing the full-frame clamp with two
  illustrative fixed patches of radius 15 mm, centred at (646.205, ±88, 0) mm,
  gave 6.159 mm and moved the peak to the frame. The alternative supports
  are a numerical experiment. No physical fixture has been validated.
- Halving bond modulus gave 1.420 mm. Halving fastener stiffness, seat stiffness
  or the seven override moduli individually gave 1.329, 1.334 and 1.338 mm.
  These values use the original full-frame restraint at 6.8 mm.
- In an 80 × 10 × 10 mm homogeneous prism with zero Poisson ratio, the C3D4
  extension test reproduced the exact 0.008 mm movement. With end traction
  proportional to depth, the exact bending solution has 0.064 mm transverse
  movement. One, two, four and eight layers gave 0.0154, 0.0351, 0.0527 and
  0.0607 mm. A quadratic C3D10 solve on the same one-layer corner mesh
  reproduced 0.064 mm. This benchmark tests the formulation separately from
  the aircraft. No C3D10 aircraft solution is claimed.

**The installed response remains mesh-sensitive.** Establish the physical
restraint or balanced load case first. Resolve the thin members and the
wing-root interfaces, then compare local responses at matched positions
against independently measured deflections and strains with uncertainty.
Set acceptance limits appropriate to the decision before using those
results for sizing or release.


### CFD refinement at fixed structural resolution

The separate CFD trial held the 14 mm structural mesh, operator, supports,
mass, accelerations, opposing pressure and flow conditions fixed. Both
fields used the same exterior STEP and first-order steady Euler scheme.
The first refined run failed the WHISPER energy check. Its replacement
reached the 2100 iteration limit before the tighter optional density
stopping target. It passed WHISPER's unchanged release criteria.

| CFD cells | Wall triangles | Pressure Z (N) | Pressure Y (N) | Max projection gap (mm) | Peak displacement (mm) | Peak von Mises (MPa) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 89544 | 28486 | 723.86 | -8.21 | 4.768 | 0.6559 | 85.05 |
| 187648 | 50296 | 704.88 | 4.76 | 2.134 | 0.6772 | 88.28 |

The reconstructed vertex totals matched the histories within 2.1e-7 N
and 2.1e-7 N m. On the original field, using the linear pressure integral
changed the moment vector by about 0.0035% of its native magnitude.
Vertical force dropped 2.62% relative to the original field. The lateral
force changed sign. Further resolution, domain and symmetry checks are
needed before using the aerodynamic result for prediction.

```powershell
python -m anvil.fitted_verification flight-14mm --alternative-pressure alternate-pressure --output pressure-repeat.json
```
