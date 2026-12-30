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
