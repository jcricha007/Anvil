# ANVIL 0.57 — native Vulcan pressure-load acceptance

This acceptance starts from `aero/Dumb_Bodies_CFD/Vulcan/Rev_001/aircraft_cfd.step`, runs native WHISPER/SU2, integrates its released pressure onto a structural mesh, runs CalculiX, reopens the evidence, and displays the loaded model in ANVIL. It uses the exact source SHA-256 `1219d169b0fa1e384f1a231692b60c99073a0d55bf17ae4d5cba7ee5c0c347cf`. The source STEP is retained unchanged.

## Model and numerical scope

The default case is a **software integration demonstration**, not a flight-strength result:

- Steady, first-order inviscid Euler, Mach 0.3, angle of attack 2°, 101325 Pa and 288.15 K. No wall shear, turbulence, thermal loads, propulsion or two-way deformation feedback.
- SU2 `FREESTREAM_PRESS_EQ_ONE`; native pressure is converted back to pascals with the captured freestream pressure. Linear conservative-state pressure follows the configured constant-gamma ideal gas. Unknown scaling and unbound reference pressure are rejected.
- Opposing pressure is 101325 Pa. All standard WHISPER release gates remain active, including every equation residual, residual drop, coefficient stability and captured-run integrity. Solver stopping targets density residual −9. A completed solver process alone cannot release loads.
- One homogeneous, filled CAD continuum: E = 70 GPa and ν = 0.33. This STEP does not define airframe skins, spars, joints, composite layups or actual material assignments.
- XYZ restraint on nodes with 0.70 ≤ x ≤ 0.85 m and |y| ≤ 0.08 m. This is a declared fixture clamp, not a free-flight support model.
- Gmsh 4.15.2, native SU2 8.5.0 and CalculiX 2.23 with PyCCX 0.2.0. CFD body sizing is 30 mm, narrow-feature sizing 1 mm, with an explicit 50 mm transition. Gmsh user configuration files are disabled in both mesh workers.

`VulcanStudy` JSON can change the documented numerical, material and clamp inputs. Spatial order is explicit. Changing a study invalidates its identity; runs always use a fresh output directory. No convergence thresholds are weakened to obtain a result.

## Shared pressure boundary

The structural volume is meshed inside the **retained CFD wall triangles**. C3D10 mid-edge geometry is straight, so the fluid and structural exterior represent the same faceted CAD boundary. The structural volume must remain within 2% of the imported CAD volume and pass ANVIL's connectedness, conformity and sampled positive-Jacobian checks. Mesh quality warnings are retained; neither this volume check nor successful solver checks establish mesh independence.

The `shared-quadratic` transfer requires every CFD triangle to match exactly one structural exterior face, identical corner coordinates, consistent outward normals and straight structural mid-edges. It integrates linear pressure against the six quadratic structural face shape functions. Force and moment balance are independently checked. Missing faces, moved corners, curved mid-edges, reversed normals and unknown transfer options fail closed. The separate bounded projection path in ANVIL 0.55 remains available for independently generated meshes.

Full-airframe models admit at most 150,000 nodes and 75,000 C3D10 elements. Native files remain bounded at 128 MiB each and 512 MiB in aggregate; compact derived JSON avoids unnecessary size inflation. The static FRD topology reader supports long ASCII element IDs, including IDs above 9,999 that PyCCX 0.2.0 truncates. Native field parsing, topology binding and physical checks remain mandatory.

Vulcan explicitly selects displacement-rounding interval verification. CalculiX DAT prints displacement with six decimal places in scientific notation. On thin elements, differentiating those rounded nodal values amplifies their rounding error. The reader derives half-unit bounds from the actual tokens, and the verifier propagates them component by component through the strain gradients. The kinematic check applies the existing `2e-4` threshold to discrepancy beyond those bounds; raw discrepancy and propagated uncertainty are retained in `precision_diagnostics`. Other physical checks keep their original definitions. Existing cases without this explicit provenance selection retain strict verification. This accounts for output resolution; it does not certify accurate local strain in ill-conditioned elements.

## Run and reopen on Windows

From a checkout containing this PR stack, with the existing ANVIL/WHISPER environment and native solvers installed:

```powershell
& .\structures\anvil\scripts\Validate-ANVIL-Vulcan.ps1
```

The script discovers the standard local environments and native solver locations. Explicit `-Python`, `-Step`, `-SU2`, `-Calculix`, `-Study` and `-Output` parameters override them. `-NoView` runs acceptance without opening a window. It preserves native logs and `acceptance.json` on failure and refuses to overwrite an existing output directory.

The equivalent Python entry point is:

```powershell
python -m anvil.vulcan_pipeline --step <aircraft_cfd.step> --output <new-folder> --su2 <SU2_CFD.exe> --calculix <ccx_static.exe> --view
python -m anvil.vulcan_pipeline --inspect <completed-folder> --view
```

`--inspect` launches no solvers. It verifies captured input hashes and the pinned STEP, reconstructs the declared study, replays pressure extraction and structural results, and checks the CFD/FEA binding. Moving the entire completed folder is supported. Failed and incomplete runs cannot be opened as accepted results.

For structural iteration, `--cfd-run <retained-native-run>` can reuse an existing CFD execution only when its canonical case, mesh bytes and numerical configuration exactly match the newly prepared request. Normal convergence and integrity checks still run, and the pressure bundle captures its source evidence. A raw CSV cannot substitute for a recorded execution.

The viewer opens nodal von Mises stress and an undeformed feature outline. Use the field selector for displacement/stress and the deformation scale control for visual magnification. **CFD pressure** switches to gauge pressure in reference coordinates; structural field/scale controls are disabled until switching back. Actual displacement and the display scale are labelled separately. The guided pressure-study dialog also offers the explicit shared-boundary integration mode. Stress at clamps and sharp features requires mesh-sensitivity review; an attractive contour is not a strength qualification.

## Validation

Automated coverage includes shared-boundary force/moment conservation, exact quadratic virtual work, missing/altered geometry rejection, cancellation/failure retention, pressure scaling from primitive and conservative native fields, prepared-package replay and tamper rejection, long FRD IDs, and the existing planar/curved coupling regressions.

Native acceptance evidence is recorded separately from manufactured test fixtures. Final observed results and timings belong in the PR validation record and the retained run's `acceptance.json`.

The observed native evidence (`VULCAN_NATIVE_EVIDENCE.json` in OXCART) records 21,220 CFD pressure points, 135,712 structural nodes and 68,288 C3D10 elements. All CFD release gates and native structural checks passed. The documented fixture's maximum displacement was 0.120396 mm; maximum averaged nodal von Mises stress was 14.6337 MPa. These values describe this idealized model only. The final combined run reused the identical verified native CFD execution, preserving its original output and all convergence checks.

Actual native stress contours, shown with 100x visual deformation:

![Vulcan native nodal von Mises stress in pascals; geometry magnified 100x](images/vulcan-stress.png)

Actual native CFD gauge pressure on the undeformed reference geometry:

![Vulcan native gauge pressure in pascals](images/vulcan-pressure.png)

Primary implementation references: [SU2 8.5.0 Euler scaling](https://github.com/su2code/SU2/blob/v8.5.0/SU2_CFD/src/solvers/CEulerSolver.cpp), [native compressible output](https://github.com/su2code/SU2/blob/v8.5.0/SU2_CFD/src/output/CFlowCompOutput.cpp), [Gmsh discrete entities](https://gmsh.info/doc/texinfo/gmsh.html), and [CGX result-format specification](https://www.dhondt.de/cgx_2.20.pdf), §11.4.
