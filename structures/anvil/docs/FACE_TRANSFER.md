# Finite face transfer and section stress

In the installed assembly mesh settings, **Finite face joints (JSON)** optionally replaces individual spring stencils. The default empty object preserves existing studies. Select the exact connector label. For example, these two selections apply to the synthetic wing.

~~~json
{
  "Skin|Root": {"centre_mm": [0,0,3], "normal_a": "-Y", "rectangle_mm": [8,2], "divisions": 16},
  "Spar|Root #1": {"centre_mm": [0,0,0], "normal_a": "-Y", "radii_mm": [0.5,0.95], "divisions": 16}
}
~~~

The normal points outward from A. Dimensions follow the two remaining installed axes in XYZ order. The rectangle must match the scheduled bond area. An annular seat must share its centre, axis and inner radius with the scheduled hole. Choose the outer radius from the actual load footprint. Integration sites must lie on coincident opposite planar faces. Review the outline separately for gaps between sites. A seat represents linear load spread on undrilled solids. Use the drilled-bearing model for a machined hole.

The same scalar interpolation and its transpose transfer relative motion and restoring force. Each footprint conserves the total scheduled stiffness. The rectangle uses composite Gauss integration. Annuli use equal-area radial bins. Vary the number of divisions separately from mesh size. The application records the selected faces with the solution.

## Repeat the comparison

~~~powershell
python -m anvil.wing_faces .\wing-shear --case shear
python -m anvil.wing_faces .\wing-couple --case couple
~~~

The [generator](../src/anvil/wing_faces.py) also replaces the two internal bonds by their full rectangular faces. Each run solves three meshes at 16 divisions and repeats the fine mesh at 32. Inspect faces.json and the original [point-spring series](WING_REFERENCE.md) together. The annular outer radius is illustrative. Local stresses have no measured acceptance basis.

| Case | Order | Last peak change, adhesive / seat | Change from doubling integration, adhesive / seat |
| --- | --- | --- | --- |
| Shear | C3D4 | 6.82% / 15.60% | 0.244% / 0.026% |
| Shear | C3D10 | 2.90% / 23.73% | 2.901% / 0.034% |
| Couple | C3D4 | 18.35% / 22.76% | 0.040% / 0.027% |
| Couple | C3D10 | 4.08% / 18.21% | 0.005% / 0.031% |

## Check the transferred load away from the edge

A fixed cut at Y = 2 mm integrates the +Y stress trace in each member from the outboard elements. Three triangle points integrate stress and first moment on the aligned straight elements. The scalar below is the largest absolute normal stress reconstructed from axial force and two bending moments over the full rectangular section. It excludes shear and local concentrations.

| Case, C3D10 | Coarse MPa | Middle MPa | Fine MPa |
| --- | ---: | ---: | ---: |
| Shear, skin | 0.424763 | 0.426556 | 0.426928 |
| Shear, spar | 0.552825 | 0.528330 | 0.509708 |
| Couple, skin | 0.503656 | 0.465733 | 0.462687 |
| Couple, spar | 0.528357 | 0.500208 | 0.486175 |

The last quadratic section changes were below 4% in these four comparisons. Keep the raw peaks and their original two-step checks open. In particular, the seat remains mesh sensitive. Obtain the actual washer footprint, bore, clearances and joint stiffness before deciding which transfer model is representative. Compare measured section strains and local response independently.

## Drilled root and radial clearance

The [drilled comparison](../src/anvil/wing_bore.py) cuts a through-hole in the 2 mm root and a blind bore into the spar. It writes a new STEP kit, complete connection schedule, three solved installations and bore.json. Only the three bonded interfaces use rectangular finite faces. The pin uses the bore walls. Selecting an annular face on top of a bearing model is rejected. Axial retention remains elastic. The compression-only trial neglects friction, washer clamp pressure and opening under the head.

~~~powershell
python -m anvil.wing_bore .\drilled-shear
python -m anvil.wing_bore .\drilled-couple --case couple
python -m anvil.wing_bore .\drilled-linear --order C3D4
python -m anvil.wing_bore .\fit-sensitivity --fit fit.json
~~~

Use a fresh folder for each run. Example fit.json for an illustrative clearance change, with both diameters in mm and stiffness in N/m, follows.

~~~json
{"origin":"illustrative","source":"synthetic fit sensitivity","hole_mm":1,"pin_mm":0.9999,"depth_mm":1.5,"fastener_n_m":10000000}
~~~

For measured dimensions, set origin to "measured dimensions" and record the specimen, gauge, revision and stiffness basis in source. The geometry remains the synthetic wing. Use 0.8 to 1.3 mm holes, 1 to 3 mm engagement and pins from 90% to 100% of the hole diameter. This reference excludes interference fits. The default 1 mm pin has zero radial clearance. The fit above has 0.00005 mm radial clearance.

Hold each fit fixed for three bore targets of 0.40, 0.28 and 0.20 mm. The old undrilled probe lies in the new void. Sample the ligament at (0, 0.73, −0.8) mm with a fixed 1.7 mm radius. Changes below use the finer result as denominator and refer to the final refinement of the compression-only trial.

| Case | Peak stress change | RMS stress change | Peak bearing pressure change | Active spar wall at fine resolution |
| --- | ---: | ---: | ---: | ---: |
| C3D4 shear | 11.56% | 3.23% | 2.21% | 48.6% |
| C3D10 shear | 5.06% | 1.71% | 1.67% | 49.7% |
| C3D10 couple | 4.69% | 1.80% | 1.57% | 52.7% |
| C3D10 shear with illustrative clearance | 4.93% | 1.79% | 1.99% | 16.1% |

The interface pressure settles faster than the local peak. The quadratic shear peak missed 5%, and the peak moved more than a previous median edge in all four series. Keep local strength open. Inspect the machined bottom radius, contact footprint, restraint and measured strain before selecting a model. The new probe and geometry prevent a direct percentage comparison with the undrilled seat.
