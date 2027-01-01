# Printed component evidence

## Verify the kit and mass

Open **Geometry → HELIX printed CAD** and select the exported printed.json. Keep any mass-*.json files beside it. Each contains a specimen identifier, scale reference, support-free mass in grams and an exact STEP assignment. Readings from another export are excluded. Inspect the mean, scatter and signed model error before deciding whether to change the process. Missing measurements leave the result uncorrelated. No automatic density or strength adjustment is applied.

ANVIL integrates the actual ten-node tetrahedra using four Gauss points per element. The same rule is used for mesh volume, CG and approximate central inertia. Compare the results in `mesh-printed` under `mesh_properties` with the original CAD properties. The reader rejects inconsistent stored mesh volumes and a CG discrepancy exceeding 2% of the mesh bounding diagonal. That coarse registration guard does not establish convergence. Inspect the individual CG offsets in mm and refine until mass, inertia, compliance and stress metrics are stable for the intended decision.

## Choose material directions

1. Save a card template in Setup and enter reviewed properties for the deposited material. Preserve the STEP hash. The default `direction_mode` is `uniform`. Existing card and archive formats still use a single material frame.
2. For a new HELIX sliced plate, use `"direction_mode": "roads"`. Set `axis1_deg` to zero to follow extrusion, or specify a tested offset from that direction. Axis 3 remains the build normal. A parametric grid or a kit missing registered paths cannot be solved in this mode.
3. Select **Solve with print card**. The solver locates the quadratic reference centre of each tetrahedron inside a registered rectangular sweep. It selects the nearest centreline at overlaps, resolving ties in export order. Angles are undirected and rounded to one degree. Uncovered centres stop the study. Inspect **Road angle in bed (deg)**, overlap counts and both utilization contours. The CSV, VTU and replayed results use the same assignment.

Each group receives its own rotated stiffness matrix in the native CalculiX deck. Independent stress recovery and limit calculations use each element's frame. The orientation map is piecewise constant. A coarse tetrahedron can cross several lines or layers. Mesh refinement and review of the actual sliced part are essential. Perfect bonding, constant material properties and a linear response are assumed.

## Compare deposited-material coupons

Use **Setup → Compare print coupons** to select a filled card. Choose Yes to create a blank record or No to read a completed one. The same operations are available in PowerShell.

```powershell
python run_anvil.py --cli print-coupons card.json --template coupons.json
python run_anvil.py --cli print-coupons card.json --measurements coupons.json
```

Identify the test report or lot in `source`. Keep the card, STEP and condition fields unchanged. Enter independent specimen IDs and measured properties in MPa, with dimensionless Poisson ratios. Use 1, 2, 3 for normal properties and 12, 13, 23 for pairs. Repeat rows for separate specimens and remove unmeasured rows. Duplicate readings of the same property, direction and specimen are rejected.

The report lists missing directions, sample counts, means, ranges and sample standard deviations. The difference is card minus mean, divided by the absolute mean for percentages. Zero means have no percentage. A strength input above the sample minimum is flagged for review. Complete coverage alone does not establish a design allowable.

## Experimental opening test

```powershell
python run_anvil.py --cli print-opening card.json opening.json
```

Use a symmetric, slender double-cantilever specimen with the arms aligned to material direction 1 and layer normal along 3. This independent beam model uses the card's first Young modulus and a separate measured interface law. The interface peak must come from applicable bond data. The program never converts a bulk tensile limit into fracture energy.

The following input illustrates the file format with synthetic values. Copy `card_sha256` from the coupon template for the selected card. Replace the values with the specimen dimensions and test data. Enter full jaw separation in increasing positive mm, and the force on one arm in N. Omit `measured_force_n` for prediction only.

```json
{
  "card_sha256": "replace-with-card-digest",
  "source": "Synthetic example only",
  "length_mm": 60,
  "width_mm": 12,
  "arm_thickness_mm": 3,
  "precrack_mm": 15,
  "normal_stiffness_n_mm3": 1000,
  "normal_peak_mpa": 10,
  "fracture_energy_n_mm": 0.22,
  "elements": 120,
  "opening_mm": [0.05, 0.10, 0.15, 0.20],
  "measured_force_n": [1.0, 2.0, 3.0, 4.0]
}
```

The two arms deform symmetrically. A bilinear law reaches the peak at peak stress divided by interface stiffness. Full release occurs at twice the fracture energy divided by peak stress. Damage retains the largest prior opening and unloads along the degraded secant. Compression uses the original stiffness in the bonded region. The initial slit has no springs. The output records equilibrium residuals, force, fully released interface length beyond the starter slit, final damage and optional force errors. Released length sums fully failed tributary lengths, so it can be mesh sensitive.

Repeat the analysis with smaller increments and finer elements to resolve softening. A missing stable ligament or failed force and moment balance stops the run. The method omits arm shear, large rotation, mixed-mode effects, friction, fatigue and dynamic crack jumps. It does not insert cracks into a printed aircraft mesh. For context see the [NASA interface damage study](https://ntrs.nasa.gov/citations/20010044119). This implementation uses a separate simplified Mode I model.
