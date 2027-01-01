# Installed wing reference

Run from the repository root in the ANVIL workbench environment with Gmsh 4.15.2. Use a new output directory for each run. No WHISPER, HELIX or SKYFALL service is needed.

```powershell
python -m anvil.wing_reference .\wing-check
$case = Get-ChildItem .\wing-check\shear-C3D4 -Directory | Select-Object -First 1
python -m anvil.wing_reference $case.FullName --replay
```

This synthetic specimen tests the installed solver and its evidence files. The generated kit contains real STEP blocks, a connection schedule and a HELIX installation record. The reference uses a reproducible structured tetrahedral mesh. The regression suite also imports the same member STEP files through the ordinary Gmsh path. The rectangular spar uses the web role. The single scheduled fastener uses ideal springs without a machined hole.

## Z1 · Independent balances

X is chordwise, Y runs outboard from the root, Z points up. The entire root block is restrained. There is no gravity. The surface load occupies the rib within 5 mm of its centre (0, 13, 0) mm. Both resultants use the origin. The shear moment is 0.013 m times 1 N. The couple is a separate load.

| Case | Applied force N | Applied moment N m | Expected support force N | Expected support moment N m |
| --- | --- | --- | --- | --- |
| Shear | (0, 0, 1) | (0.013, 0, 0) | (0, 0, −1) | (−0.013, 0, 0) |
| Couple | (0, 0, 0) | (0.010, 0, 0) | (0, 0, 0) | (−0.010, 0, 0) |

Each of the six components must agree within 1e-7 N or 1e-9 N m. Inspect `reference.json` in each study for the reviewed preview, mesh, solution, member loads, joint forces, energy, materials and fixed probes. Replay reassembles the operators and compares stored fields. The tests also break the only rib attachment, swap moment axes and alter a material record or captured STEP. The synthetic alloy and spring constants have no measured basis. Keep the reference separate from design allowables.

## Z2 and AA · Paired sites and connection trials

```powershell
python -m anvil.wing_series .\shear-study --case shear --ccx $env:ANVIL_CALCULIX_EXECUTABLE
python -m anvil.wing_series .\couple-study --case couple
```

Omit the entire `--ccx` option without CalculiX 2.23. The ordinary series uses 360, 2,880 and 9,720 tetrahedra per order. The through-wall-only comparison doubles the middle linear mesh divisions in skin Z and web X. The 1.7 mm review spheres remain on the same members at (2.31, 0.87, 3) mm and (0, 0.73, −0.43) mm. Each location has an independent displacement and wall probe. The existing local diagnostics check both successive changes at 5%, count cells, compare mesh quality and flag peak motion. Zero denominators stay under review.

Inspect `series.json` for the applied identities, root forces, peak coordinates, RMS, P95, raw peaks, wall chords, displacement, trial changes and optional cross-check. The four middle-mesh trials double the number of adhesive samples at fixed total stiffness, reduce the skin bond width from 8 to 6 mm, offset the scheduled fastener by 0.4 mm, or clamp only the back face of the root. Each trial varies one assumption. Compare the largest effects only over these specific perturbations.

For the follow-up comparison with coincident faces and a fixed section cut, see [finite face transfer](FACE_TRANSFER.md).

### First synthetic shear series

| Order and site | Peak at 2 mm (MPa) | Peak at 1 mm (MPa) | Peak at 2/3 mm (MPa) | Last peak change |
| --- | ---: | ---: | ---: | ---: |
| C3D4 adhesive | 0.337 | 0.567 | 0.563 | 0.68% |
| C3D4 seat | 0.759 | 1.260 | 1.637 | 22.98% |
| C3D10 adhesive | 0.593 | 1.625 | 1.831 | 11.26% |
| C3D10 seat | 1.448 | 2.655 | 3.749 | 29.18% |

**All four results require review.** Both coarse-mesh fields agreed with CalculiX within 1e-5 relative L2. The last C3D4 adhesive P95 change was 10.31% despite the small peak change. Sampling had the largest tested effect on the adhesive peak and seat placement on the web peak. Treat these as leads for physical measurement. The scheduled spring ring omits bore contact. Neither raw peaks nor regional statistics establish joint capacity. Preserve peaks while obtaining measured footprint, bore, fixture compliance and a reasoned stress averaging distance.
