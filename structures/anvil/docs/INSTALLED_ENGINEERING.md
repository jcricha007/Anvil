# Installed engineering studies

Open **Loads and CFD → HELIX installed assembly**. Solve or reopen a reviewed case and select **Studies**. These separate trials run in the isolated worker. Each one replays the baseline, checks the preview and solution identities and leaves the original solution and strength margins intact. Changing inputs clears the result. **Export evidence** writes a new JSON file containing inputs, outputs and both identities. An exported digest checks consistency only.

## Studies added after Y

The [wing reference](WING_REFERENCE.md) exercises two load paths and two element orders. Use the same solved baseline for [joint calibration](FIXTURE_CORRELATION.md), [load and material comparisons](SHARED_STUDIES.md), [harmonic vibration](INSTALLED_VIBRATION.md) and [thermal expansion](INSTALLED_HEAT.md). With retained pressure, run the [WHISPER audit](INSTALLED_PRESSURE.md). Include one selected review per [VALINOR revision](PORTABLE_STUDY.md).

## O-R checklist

- [x] O. Queue the initial Vulcan preview and hidden mesh redraw until the workbench is shown. Discard the preset on geometry edits or a newer mesh. The Windows pressure regression now covers replacement before show.
- [x] P. During local refinement review two successive changes in displacement, volume, RMS, peak and volume-weighted P95 of cell stresses. Flag peak travel over one previous median edge, low shape quality or a sample with fewer than 20 cells. The latter is a sampling warning. The original peak always remains visible.
- [x] Q. **Clamped bond and friction** adds a separate clamped interface in parallel with one retained bonded patch of up to 64 sites. Enter the total preload, signed unit normal from B toward A, total normal and tangential stiffness, friction coefficient and increment count. Both clamp stiffnesses and preload are distributed in proportion to the bond springs. Check results with more increments.
- [x] R. **Load paths and service openings** removes each connector or member in turn from the attachment graph and counts bodies cut off from all fixtures. Parallel joints remain distinct. Check the actual interpolation segments against hatch bounds and optional installed keep-out boxes. Bearing checks use the host bore nodes. Missing opening bounds remain unresolved.

Example of the service box input in installed mm. Replace the example with your actual HELIX names and dimensions.

```json
[{"name":"Opening.Avionics","skin":"Wing.Right.Skin","minimum_mm":[120,340,12],"maximum_mm":[180,410,35]}]
```

The graph checks connectivity only. The axis-aligned bounds can overstate interference on a swept or curved panel. Review any flagged geometry in HELIX. The clamp uses a self-balanced constant preload, unilateral normal bed and incremental elastic stick with Coulomb slip. Opening removes compressive contact and resets tangential history. The bond stays elastic. The solver condenses the free structural compliance to the patch, then verifies full equilibrium. Use restrained assemblies of up to 180,000 nodes. The separate radial clearance trial, tensile rupture, bolt relaxation and damage are outside this model.

## Aircraft evidence and remaining verification

- [x] Replay the 59-member right wing case with the retained pressure and assumed 8 mm load spread. For 3, 1.5 and 1 mm targets, the 12 mm sphere gave P95 of 1.346, 1.456 and 1.451 MPa. Peak travel was 6.70 mm then 6.28 mm. The last peak magnitude changed by 18.62% while P95 changed by 0.38%. Status remains **review**.
- [x] Open the Windows workbench on the 60-member example and run the service and route study. It reported 18 single losses and one checked hatch.
- [ ] Verify both competing wing-root sites with measured bond dimensions, through-wall resolution and fixture conditions. A stable percentile cannot clear an unresolved peak.
- [ ] Measure preload, shear stiffness and interface friction on representative joints. Verify the model against independent specimens and repeat startup on supported Windows drivers.

## S–V checklist

- [x] S. **FOUNDRY and COREWEAVE substitutions** recomputes the restrained C3D4 or straight C3D10 stiffness, mass loads and displacement with independent assignments. Use **Assign to member** for each solid. The original solved case stays intact. Compare only quantities from the same trial.
- [x] T. **Load combinations and envelopes** scales gravity and frame acceleration together with equipment, distributed member forces, surface loads and any retained CFD load. A numbered event overrides the general Events column. The worker forms a new load before applying inertia relief on free-flight models. Compare signed resultants and independent governing cases for member stress and movement. Use **Restore** with a matching exported campaign to recover inputs and rerun.
- [x] U. **Natural frequencies** uses the restrained assembly with the same linear links, exact consistent C3D4 or straight C3D10 mass and installed point masses at their CGs. Virtual work maps the CG onto fixed-base or moving mount coordinates. Review frequencies, effective XYZ mass, peak member and free-equation residual per mode. Pin mass, separate adhesive mass, equipment rotary inertia, damping and prestress are excluded.
- [x] V. **Elastic buckling** uses the signed stress tensor of the original static load in each cell. It integrates the solid geometric stiffness and solves for positive proportional load multipliers. Original joint tangents stay linear. No initial imperfections, follower loads, contact changes, collapse or postbuckling are represented.

### Material identity and geometry

For an isotropic substitution use a single FOUNDRY card document with modulus, Poisson ratio and density. The revision and digest must agree with any HELIX pin. A name match alone cannot override a pin. FOUNDRY substitutions need the SKYFALL package. For a laminate use a retained COREWEAVE zone source or a saved laminate editor document containing its original zone. Edited draft rows do not change the source. A separate sandwich core cannot be silently merged into a stack.

Assign one complete planar member in the same global frame per zone. Confirm the zone ID, footprint and outward Z before applying. The first ply begins at the minimum Z projection. The trial checks projected thickness to 0.1% and volume divided by thickness against area to 1%. These checks cannot distinguish congruent parts. Material axes rotate by the ply angle. Enter E3, G13 and G23 in Pa and a source for the common transverse extension. Through-thickness Poisson coupling is zero. The code integrates each cut ply over the straight tetrahedron, including first moments for gravity loads. Constant cell strain cannot resolve a gradient inside a single cell. Refine through the thickness and compare against an independent coupon.

### Limits and acceptance

Sparse restrained trials use up to 180,000 structural nodes. Each additional study starts from the original sealed solution. Substitution is a separate static trial. It does not mutate density in a later modal run. For a different modal material, change the baseline and solve again. Natural frequencies and buckling multipliers require at least one physical restraint. The worker checks the residual of each returned eigenpair and returns fewer modes if the requested positive spectrum is unavailable.

- [x] Check the isotropic laminate limit, cut integration, stale revisions, exact polynomial inertia, signed geometric stiffness, dense and sparse eigenpairs, both equipment models, signed combinations and free-flight events on both element orders.
- [ ] Match the actual aircraft layup and joints. Compare modal and buckling predictions over several meshes and against measured hardware.

Local Windows replay of the 60-member, 135,417-node illustrative case with WHISPER imports blocked returned 83.52, 101.78 and 108.86 Hz. The first three positive elastic multipliers were 305.86, 310.02 and 516.60 under this specific mechanical loading. Relative eigenpair residuals were below 2.5e-8. These are software regression references for this model only. They do not give aircraft operating limits.

## W–Y checklist

- [x] W. **Composite ply failure** recomputes a section substitution on the installed assembly. Enter positive longitudinal tensile and compressive limits Xt and Xc, transverse limits Yt and Yc, and in-plane shear S12 in MPa. The name and revision must match the retained material. Record the source, condition and stress factor. For signed maximum stress, the largest absolute factored stress divided by its applicable signed limit governs. The report keeps that cell's three stresses together, with margin equal to reciprocal utilization minus one. A zero demand has no numerical margin. See [ply assessment](PLY_ASSESSMENT.md) for the optional Tsai-Wu criterion and cut-vertex recovery.
- [x] W. **Isotropic fatigue damage** uses the peak equivalent stress of one member from the baseline. Enter a fully reversed stress-amplitude curve for that exact material and condition. Supply positive stress amplitudes in MPa in increasing order, each with a decreasing life in cycles. Each duty block multiplies the reference amplitude. The report uses log-log interpolation and sums cycles divided by life. Any extrapolation stops the calculation. An optional lower-life curve gives a separate upper damage sum.
- [x] X. Review the study tree and select a trial layer in the main field selector. Member colors represent a summary value over the member. Grey indicates no value. Modal colors are each member's largest translation magnitude divided by the global maximum for that mode. The overlay leaves the underlying geometry undeformed. Editing study inputs clears the layers and report. Double-click a member in the tree to isolate it.
- [x] X. **HTML report** saves a printable, self-contained record of assumptions, outputs, submitted data and baseline digests. Use a new file name for each export. **Export evidence** keeps the machine-readable JSON. Both files can include material source records and measurements.
- [x] Y. **Axial benchmark** assembles a separate 10 mm cube with zero Poisson ratio and E of 2 GPa. Under 400 N the expected extension is 0.020 mm, reaction is −400 N and strain energy is 0.004 J. Both element orders must satisfy the displacement, reaction and energy checks.
- [x] Y. **Compare measured displacement** interpolates the solved displacement at each sensor from the enclosing linear or quadratic element. Use signed X, Y or Z readings in installed axes. Points outside the named member and duplicate specimen/sensor/axis combinations are rejected. The summary reports error against each individual tolerance and overall RMS error.

Use this UTF-8 CSV header for physical measurements. Supply one row per reading, with up to 256 rows. The selected solved case provides the baseline identities. Verify matching hardware revision, fixtures, instrumentation axes and applied load before importing.

```csv
specimen,sensor,member,x_mm,y_mm,z_mm,axis,measured_mm,tolerance_mm
```

- [ ] Supply representative allowable data and measured S-N curves, demonstrate convergence at the governing site and compare independent deformation measurements. A test of manufactured data checks the code only.
- [ ] Investigate progressive failure, off-axis or nonproportional fatigue, mean stress, load sequence effects and adhesive damage separately. The current checks make no claim about delamination, damage propagation or residual strength.

### Local Windows walkthrough

The retained 60-member installation was reopened in the desktop dialog. An isolated load campaign returned all member peaks, the viewer displayed its stress envelope, and a printable report was generated in memory. Editing a case cleared both the overlay and the evidence. The benchmark then ran in the same window. The independent numerical suite also ran with WHISPER imports blocked. Test traces and material limits were manufactured for code checks. Independent hardware readings are outstanding.
