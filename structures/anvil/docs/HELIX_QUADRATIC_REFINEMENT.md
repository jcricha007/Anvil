# Quadratic elements and local refinement in ANVIL

For a HELIX [installed assembly](HELIX_INSTALLED_ASSEMBLY.md), two questions
matter here. Does higher-order interpolation improve bending on a fixed mesh?
Does the predicted response stabilize when the joint mesh is refined?
In the WILLOW example, the bending benchmark passes. The local peak stress
still changes significantly and moves between wing roots.

## Set up a study

1. In the ANVIL 3D workbench open **More → Loads and CFD → HELIX installed
   assembly**. Open a HELIX STEP kit or reopen a previous study. Review
   materials, load definitions, seats and supports before previewing.
2. Keep the global target on **Study**. On **Mesh** choose **C3D4** (default)
   or **C3D10**. Leave either local size blank to disable that refinement.
   Sizes and radii are in mm. For example, enter 14 globally, 6 at the root
   with a radius of 10 and 1.2 at the bore with a radius of 4.
3. Review **Median edge [mm]**, **Show mesh edges** and **Mesh mean ratio**.
   Isolate a member such as Wing.Right.Root.Fitting. A target is a sizing
   request. Curvature and feature resolution also affect the final grid.
4. Solve the reviewed preview. Use **Verify → Mesh, loads and energy** and
   **Compare mesh**. A stored multi-patch restraint can be retained during
   remeshing. Selecting one member replaces it with a single support.
5. For an order comparison, keep the parent mesh, installation and loads
   identical. ANVIL hashes each member's corner positions and connectivity.
   For a size comparison, keep element order fixed and lower the global
   target or tighten local sizes with unchanged active radii. The cell
   count must increase. The pressure evidence, materials, restraint and
   connector settings must match. Compare the displacement at shared
   coordinates as well as the peak value, member and position.

A repeatable check from the ANVIL environment with the example studies
extracted in the working directory is

```powershell
python -m anvil.fitted_verification q10-global q10-6-1p2 q10-4-0p8 q10-2p8-0p56 --benchmark --output repeat.json
```

Use a fresh output filename. Add `--fixed-seats` to repeat the later solves
with the first study's supplemental seat locations. This needs a solver.

## Implementation and scope

- The Gmsh background field uses measured wing-root contact samples in
  the installed frame and spheres along each drilled segment, including
  the entry and exit. Fields apply only to the respective parts. The
  smallest overlapping target wins. The field transitions back to each
  member's ordinary size. Unrelated stock sweeps stay unchanged.
- Each part gets one midpoint per unique edge. C3D10 has straight edges,
  quadratic displacement interpolation and four integration points.
  Coincident members remain separate. Reopening checks edge ownership,
  midpoint positions, element order, volume and the retained evidence.
  The C3D4 default and earlier linear previews remain readable.
- The consistent body loads use weights of −1/20 per corner and 1/5 per
  midside node. A six-node triangular face receives WHISPER pressure
  using seven integration sites per wall triangle. The projection checks
  force, moment and virtual work. The physical sites for supplemental seats
  start from corner samples. Their affine interpolation and the pressure
  projection are rebuilt for each mesh, so changing order also changes
  discrete load and attachment weights.
- Stress is the maximum von Mises value across each element's integration
  points. Reported locations are the corresponding cell centres. The
  independent check uses opposite-face normals for the spatial gradients,
  integrates strain energy, adds connector energy and compares the sum with
  half the final load dotted with displacement. Hole diagnostics pool
  these cell peaks by volume inside fixed three-diameter spheres. They do
  not represent a bearing allowable or an average over the bore wall.
- The parent limits are 260,000 corners and 800,000 cells. The upgraded
  mesh can have up to 1.4 million nodes. SciPy handles smaller cases.
  For C3D10 above 260,000 total nodes, use **Choose oneMKL library** or
  set `ANVIL_MKL_RT` before launch to the absolute path of a trusted local
  Intel oneMKL LP64 runtime. This optional native dependency is not bundled.
  The path is never taken from a study. PARDISO uses an upper symmetric
  sparse matrix, checks the factor memory estimate and rejects perturbed
  pivots. The largest assembly may require substantial RAM. Replaying a
  stored solution evaluates internal forces without refactorization.
- The optional CalculiX 2.23 comparison checks every node and all four
  point records per quadratic element on smaller models. Large stress
  listings exceed the worker's 128 MiB per-file budget. The full WILLOW
  quadratic studies below used oneMKL, with independent residual, stress,
  energy and replay checks in ANVIL.

## WILLOW results

The 59-member assembly uses the same WHISPER wall field (28,486 triangles),
gravity and frame acceleration as the [linear series](HELIX_NUMERICAL_VERIFICATION.md).
Both supports are illustrative. Seven elastic overrides and 12 additional
seat definitions remain assumptions. The global target is 14 mm in every row.
Only the two wing skins, two backing fittings and fuselage skin gained cells.
Active root and bore radii were 10 and 4 mm. Changes use the finer value as
the denominator.

| Frame.03 fixed | Root / bore target (mm) | Nodes | Cells | Peak (mm) | Peak (MPa) | Peak member | Work (J) |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| C3D4 | Off | 136,352 | 377,237 | 0.656 | 85.1 | Right wing skin | 0.0526 |
| C3D4 | 6 / 1.2 | 146,357 | 421,957 | 0.861 | 37.4 | Fuselage skin | 0.0654 |
| C3D4 | 4 / 0.8 | 160,722 | 486,741 | 1.057 | 45.5 | Right wing skin | 0.0761 |
| C3D10 | Off | 783,495 | 377,237 | 2.595 | 96.5 | Left wing skin | 0.1584 |
| C3D10 | 6 / 1.2 | 854,523 | 421,957 | 3.236 | 273.5 | Fuselage skin | 0.1948 |
| C3D10 | 4 / 0.8 | 955,765 | 486,741 | 3.466 | 293.0 | Fuselage skin | 0.2067 |
| C3D10 | 2.8 / 0.56 | 1,191,614 | 645,256 | 3.609 | 341.6 | Right wing skin | 0.2146 |

- The last quadratic refinement changed displacement by 3.96%, energy
  by 3.70% and the peak stress by 14.24%. The peak moved 176.86 mm.
  The largest bore-zone RMS remained on the fuselage at right bore 1,
  increasing from 9.775 to 10.433 MPa. Surface triangle counts on the
  right fitting's outward face were 108, 426, 712 and 1,263.
- Holding all supplemental seat coordinates at the initial values on the
  tightest mesh gave 3.611 mm and 341.7 MPa. This small difference does
  not resolve the sensitivity to connector load distribution.
- Fixing two 15 mm radius patches on Frame.03 instead gave 11.043 mm and
  300.8 MPa at global sizing, then 11.733 mm and 363.1 MPa at 4 / 0.8 mm.
  The peak moved from the frame to the fuselage. Neither support is an
  established representation of the physical fixture.
- On the one-layer 80 × 10 × 10 mm prism, C3D4 gave 0.01541 mm in pure
  bending. C3D10 reproduced the exact 0.06400 mm magnitude using SciPy
  and oneMKL, and reproduced 0.00800 mm uniform extension. A separate
  CalculiX run checked the prism and a small two-member bonded assembly.
  The analytical benchmark exercises interpolation. It cannot validate
  the WILLOW load path.

**Engineering disposition** — Displacement changes are shrinking. Peak
stress remains unresolved. Next, compare distributed bearing and adhesive
load transfer against the current spring footprints, refine through the
thin skins independently of the root field, and repeat fixed-region stress
and displacement checks. Physical validation needs measured restraints,
joint and material data, a reviewed aerodynamic solution and test correlation.
These runs establish no strength margin or manufacturing release.
