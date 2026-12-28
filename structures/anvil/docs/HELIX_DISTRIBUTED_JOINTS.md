# Distributed joints and local skin resolution

## Set up a study

1. Export a new HELIX Internal Structure STEP kit. Keep the schedule, load path
   and members together. Older kits can still use the compact contact rule.
2. In ANVIL open **More → Loads and CFD → HELIX installed assembly**.
   Review the materials, loads, assumed seats and restraint. Pick the element
   order and root and bore sizes on **Mesh** as described in the
   [quadratic study](HELIX_QUADRATIC_REFINEMENT.md).
3. On **Joints** enable either transfer option independently. Both start off.
   Drilled bearing requires actual holes throughout each fastener grip.
   Distributed adhesive requires the denser contact samples in the new kit.
   Unresolved or inconsistent geometry stops the preview.
4. For a local wall check, choose a skin, two points in aircraft mm, a radius
   and 2–8 intervals. Leave **Skin** off to reuse the original sizing.
   Cross just one continuous wall, within 25 degrees of both face normals.
   Put the endpoints outside the material and avoid edges or coincident faces.
5. Preview, review the measured path and cell count, then solve and verify.
   Save each variant to a fresh directory. **Reopen** restores the choices.
   Changing the joint treatment changes the study. Keep it fixed for mesh
   comparisons. Changing just the wall target can be a refinement step.

## What the settings mean

Each drilled fastener shares one floating rigid pin across the participating
parts, including the backing fitting where present. ANVIL checks axis,
diameter, wall orientation, cylindrical area and circumferential coverage.
Tributary areas weight the radial and axial springs. Linear triangle nodes get
one third each. Quadratic triangle corners get 1/12 each and midsides get
1/4 each. The pin translates and tilts freely. Spin has no stiffness.
The axial bed models retention. The result includes member forces and local
radial traction estimates. This linear model carries both radial signs.
Clearance, preload, friction, shank bending and contact separation remain
outside its scope. The independent CalculiX spring export rejects this model.

HELIX subdivides trimmed contact triangles, partitions the samples spatially
and retains an area-weighted rule with up to 1,024 sites per interface.
ANVIL removes sites inside hybrid fastener holes and normalizes the remaining
weights to the prescribed net adhesive stiffness (modulus × net area /
thickness). The three displacement components use the same elastic law.
This is a distributed spring approximation. It cannot predict progressive
debonding or separate adhesive peel and shear failure.

The skin probe clips the line through the tetrahedra and measures the longest
in-material chord. Local remeshing tries up to four times. The longest chord
must be at most the measured material path divided by the requested intervals.
ANVIL repeats the check on replay. This criterion applies only along that
line. It gives no guarantee of aligned elements or a uniform layer count
elsewhere on the skin.

## WILLOW numerical experiments

All cases use the same captured WHISPER evidence and a C3D10 mesh with a
14 mm global size. Local root and bore targets are 4 and 0.8 mm unless
specified. The first five rows use the same illustrative full-frame clamp.
The earlier compact reference used the same grid and returned 3.4665 mm and
292.98 MPa. Both restraints are sensitivity examples. Neither is a measured
aircraft boundary condition.

| Variation | Nodes | Tetrahedra | Max displacement (mm) | Max von Mises (MPa) | Peak member |
| --- | ---: | ---: | ---: | ---: | --- |
| Distributed bearing only | 955,765 | 486,741 | 3.4662 | 138.75 | Left wing skin |
| Distributed adhesive only | 955,765 | 486,741 | 0.7653 | 13.67 | Right wing control |
| Both | 955,765 | 486,741 | 0.7653 | 13.67 | Right wing control |
| Both, 2.8 and 0.56 mm | 1,191,614 | 645,256 | 0.7731 | 13.90 | Frame 04 |
| Both, fuselage probe | 962,559 | 491,056 | 0.7652 | 13.67 | Right wing control |
| Both, two fixed patches | 955,765 | 486,741 | 10.3383 | 335.73 | Frame 03 |

On Fuselage.Skin use (702.7, 88, 42.1) to (702.7, 81, 38.75) mm,
radius 4 mm and four intervals. The initial line crossed three cells with
a longest chord of 0.806 mm. After local sizing it crossed 13. The longest
chord was 0.462 mm over a 1.920 mm path, below the 0.480 mm limit.

From the parent of the retained study folders, run these commands with
fresh report paths in the ANVIL environment.

```sh
python -m anvil.fitted_verification J-both J-tight --output comparison.json
python -m anvil.fitted_verification J-both --bond-sampling --output sampling.json
```

The second command re-solves on the same mesh with up to 256 sites per
bond, preserving total stiffness. Before masking holes the site count fell
from 55,184 to 21,668. Displacement rose from 0.7653 to 0.9959 mm and peak
stress from 13.67 to 41.04 MPa. This sensitivity exceeds the change between
the two root and bore meshes. The peak also changes member with refinement.

**Engineering validation remains open.** Establish integration convergence
and compare common locations across refinements. Calibrate joint stiffness,
replace the 12 assumed seats and seven elastic overrides with supported
inputs, measure the restraint, correlate against a loaded test article and
validate the pressure field before using stresses for sizing.
