# ANVIL build plan

**1 January 2027 | ANVIL 0.41.0 development candidate**

This page tracks the current release. Use the [verification record](RELEASE_041.md)
for exact package identity, test selection and limitations. The
[December audit](CAPABILITY_AUDIT_2026-12-30.md) and
[December Windows report](VALIDATION_2026-12-30.md) describe 0.40.0.

## Release status

Main through [#28](https://github.com/jcricha007/Anvil/pull/28) includes
the installed-study series and HELIX printed CAD reader. The following PRs
are stacked for review. Merge in order, retaining ancestry and retargeting
each successor to main. Recheck the tree and package after integration. The
[host feed change](https://github.com/jcricha007/VALINOR/pull/52) should
ship with the matching ANVIL release. A staged bridge is a development build.

| Phase | Review | Implemented and exercised | Still required |
| --- | --- | --- | --- |
| AH | [#29](https://github.com/jcricha007/Anvil/pull/29) | Versioned source manifest, staged probe, project checks | Restage merged source and verify installed host update |
| AI | [#30](https://github.com/jcricha007/Anvil/pull/30) | Declared planar pressure regions and clipped [thermal faces](INSTALLED_HEAT.md) | Curved HELIX face sets and declared internal-fluid boundaries |
| AJ | [#31](https://github.com/jcricha007/Anvil/pull/31) | Revision-bound FOUNDRY yield evidence, near-zero resolution, sizing holds | Resolve both root sites under shear and couple, then compare independent measurements |
| AK | [#32](https://github.com/jcricha007/Anvil/pull/32) | [Vibration repeatability](INSTALLED_VIBRATION.md), modal damping | Signed independent measurements and decay at the specified preload |
| AL | [#33](https://github.com/jcricha007/Anvil/pull/33) | [Thermal measurement](INSTALLED_HEAT.md) interpolation, joint comparison, material defaults | Independent Elmer comparison, measured joint coupons and installed temperatures |
| AM | [#34](https://github.com/jcricha007/Anvil/pull/34) | [Print job evidence](PRINTED_EVIDENCE.md), weighed part and assembly comparison, directional coupons | Real job, printer, orientation, FOUNDRY revision, mass, CG and coupon records |
| AN | [#35](https://github.com/jcricha007/Anvil/pull/35) | [Quadratic ply recovery](PLY_ASSESSMENT.md), optional Tsai-Wu and bounded fatigue | Sourced interactions, lower lives, physical laminate tests and resolved peaks |
| Flight controls | [#36](https://github.com/jcricha007/Anvil/pull/36) | [Domain and mesh isolation](FLIGHT_COMPARISON.md), decision limit, wall replay in Studies | Matched aircraft evidence and renewed live coupling |
| Editor | [#37](https://github.com/jcricha007/Anvil/pull/37) | Validated boundary and sensor tables, exposed-area preview and pressure outline | Review on a representative aircraft with multiple markers |

## Next engineering decisions

1. Keep the mechanical control separate. Freeze the surveyed seat, joint dimensions,
   material revisions, instrument locations, loads and limits. Require both mesh
   transitions and report section resultants separately from peak location.
   Use independent coupon and root specimens after fitting.
2. Collect modal and thermal data on the same installed configuration.
   For printed components, compare mass and CG before interpreting strength.
   Keep screening results on hold until the independent evidence is reviewed.
3. Freeze one HELIX aircraft and operating point. Vary structure, fluid volume
   and far-field extents separately. Compare OpenFOAM and SU2 only after
   independent convergence. Retain histories, wall and volume identities,
   fixed-site response, limits and the reason for any discrepancy.
4. Compare one-way motion with a predeclared design limit. If feedback could
   change the decision, perform a live small-case exchange. Require the
   initial load replay, rollback, cancellation, work balance, equilibrium
   residuals and replay before expanding the problem.

For the mechanical control, steps 1 and 2 are independent of WHISPER. Steps 3 and 4 require it. A retained pressure case always needs
the compatible reader. Sensitivity with an assumed slope is a screen.

## Four engineering gates

The checks below use synthetic structures and manufactured pressure or instrument records. Keep each gate open until its independent evidence has been reviewed. The first three can proceed without WHISPER.

| Gate | Latest result | Evidence needed to close |
| --- | --- | --- |
| 1. [Fastener and adhesive](FACE_TRANSFER.md) | A drilled STEP root and a floating pin give 5.06% shear and 4.69% couple changes in peak stress on the last quadratic refinement. Both peak locations still move. | Measure the fit, bottom radius, seat, bond footprint, stiffness and applied loads. Repeat both load cases. Check peak location, local convergence and independent strain measurements. |
| 2. [Vibration](INSTALLED_VIBRATION.md#compare-vibration-measurements) | Twelve simulated channels matched two modes across meshes with MAC above 0.99999 and recovered the imposed 2% damping. | Collect signed mode shapes, channel coordinates, preload and decay measurements on the same restrained specimen. Set the acceptance limits before matching and retain an independent test. |
| 3. [Thermal](INSTALLED_HEAT.md#run-the-exact-prepared-mesh) | ANVIL and CalculiX reproduced 310 K and 320 K on the film slab. Transient and radiation comparisons isolate space, time and nonlinear boundary errors. | Run ElmerSolver 26.2 on the pinned 423-node mesh, retain the native run and recheck every node within 0.001 K. Measure joint conductance separately for the assembly. |
| 4. [WHISPER](FLIGHT_COMPARISON.md#compare-openfoam-with-su2) | Two manufactured pressure routes agree on +0.0001 N in X. [Displaced wall exchange](WALL_EXCHANGE.md) passes on both element orders. | Lock the aircraft revision, conditions and structural control. Establish fluid mesh and domain independence for each solver. Compare pressure loads and response, then run and replay live two-way equilibrium. |

The earlier undrilled shear reference changed 2.90% at the adhesive peak and 23.73% at the spar seat. Drilling removes the old probe location. Keep the new ligament series separate. Neither series qualifies local strength.

## Delivery and open evidence

| Phase | Delivered | WHISPER dependency | Next evidence |
| --- | --- | --- | --- |
| Z | [Mechanical reference](WING_REFERENCE.md), replay and paired probes | None | Preserve as the control alongside every pressure case |
| AA | Finite adhesive and annular transfer, section resultants and original coarse CalculiX comparison | None | Check bore contact, joint and fixture response on the measured specimen |
| AB | [Signed joint fits and holdout checks](FIXTURE_CORRELATION.md) | None | Acquire independent bond, fastener and instrumented root data |
| AC | [Portable installed study and selected review](PORTABLE_STUDY.md) | Only for pressure replay | Verify distribution of the matching bridge in the host release |
| AD | [Common study inputs](SHARED_STUDIES.md), [loaded vibration and pulses](INSTALLED_VIBRATION.md) and [surface heat transfer](INSTALLED_HEAT.md) | None for mechanical and thermal baselines | Measure modes and damping, run the Elmer comparison and source joint conductance |
| AE | [History checks and load separation](INSTALLED_PRESSURE.md) for manufactured OpenFOAM and SU2 walls | Reader and retained evidence | Validate the two solver routes independently on a reviewed aircraft |
| AF | [Isolated mesh and condition comparisons](FLIGHT_COMPARISON.md) | Retained packets per condition | Establish convergence and domain independence before accepting an envelope |
| AG | [Slope sensitivity](FLIGHT_COMPARISON.md#screen-deformation-feedback) and [wall exchange with replay](WALL_EXCHANGE.md) | WHISPER reader for replay and a live participant for new CFD | Repeat the paired-solver benchmark and quantify the effect on the design |

The [installed studies](INSTALLED_ENGINEERING.md) share a reviewed baseline. A captured CFD job can be offline after capture. A pressure-loaded baseline still needs the matching reader for any study that replays it. Keep a separate purely mechanical case.

## Repeatable local checks

Use the [release groups and package checks](RELEASE_041.md#reproduce-the-release-groups) for the current candidate. Retain the narrower workflow below for the earlier engineering suite.

Use the workbench3d and test extras on Windows with Python 3.12. Run from the repository root. The [local check command](../scripts/Test-InstalledStudies.py) fails on a missing requested check, including a skipped dependency. The first command needs no adjacent application. Add any combination of integration switches when those readers and the [VALINOR bridge](../../../integration/valinor/README.md) are available. Set ANVIL_CALCULIX_EXECUTABLE to a local CalculiX 2.23 executable for the independent comparison during the series.

~~~powershell
python structures/anvil/scripts/Test-InstalledStudies.py
python structures/anvil/scripts/Test-InstalledStudies.py --valinor --whisper --foundry
~~~

Repeat after any change to the solver, study inputs, pressure reader or project packaging. Run the [standalone and host checks](../../../README.md#local-checks) separately. The engineering test package runs locally. Distribution to an installed host and physical correlation are separate checks.

### Engineering gate verification

On Windows with Python 3.12, Gmsh 4.15.2 and CalculiX 2.23, the targeted checks recorded 318 distinct passes, including all 126 standalone and VALINOR tests. Four fresh Elmer tests and seven general fluid-structure tests were skipped for missing solver evidence. The staged VALINOR package matched the source of all 379 ANVIL Python modules. The study commands completed all 93 standalone checks and all 223 checks with WHISPER, VALINOR and FOUNDRY enabled. These groups overlap.

The Windows participant test exercises WHISPER package preparation and checks the prepared mesh and configuration against an independent manufactured record. The native deformation and flow calls are substituted. A passing replay cannot establish that an aircraft response is accurate.

### Original Z-AD verification at 4e7d11a

| Targeted checks | Passed | Skipped |
| --- | ---: | --- |
| Installed assembly, wing, material and pressure regressions | 297 | 1 Intel oneMKL check |
| Existing modal, forced response, thermal and thermoelastic suites | 391 | 4 fresh Elmer checks and 5 Windows symlink checks |
| Standalone and VALINOR including local staging, desktop and host view | 126 | 0 |
| Editable thermal and vibration reviews after moving the project inputs | 2 | 0 |

These four groups contain 816 distinct passing tests. The shorter maintenance commands repeat selected checks. A missing FOUNDRY reader was also tested explicitly and returned a nonzero exit status. The structural comparisons used CalculiX 2.23 and Gmsh 4.15.2. No new aerodynamic solver run, external thermal solve or physical fixture result is included.

## Mechanical reference and acceptance criteria

### Z1 · Establish the baseline

**Implemented for a synthetic specimen.** Run the [installed wing reference](WING_REFERENCE.md) for both orders and both independent load cases.

- Add a small HELIX-compatible kit or a deterministic generator with a skin, spar, rib, root attachment and explicit load footprint. Give every part, joint, material and fixture a stable identity. Use synthetic inputs suitable for this repository. Keep user projects and hardware data local.
- Exercise a restrained unit shear case and a separate applied couple. Define the sign convention, reference point and units. For each case publish the expected support reactions and moments from a hand calculation. Add a negative control that breaks the only connection to the support.
- Store the input and mesh digests, material revisions, solution identity, element order, load resultants, member forces, strain energy and probe locations. Reuse [installed study replay](../src/anvil/fitted_study.py) and [numerical verification](../src/anvil/fitted_verification.py).

**Pass when** both loads balance about the same origin, the independent reactions agree within predeclared tolerances and a fresh process reproduces the records. A disconnected path, swapped axes, stale kit or changed material must be detected. Run from a clean ANVIL environment without WHISPER, HELIX or SKYFALL installed.

### Z2 · Measure both sites

**Implemented.** The [fixed-site study](WING_REFERENCE.md#z2-and-aa--paired-sites-and-connection-trials) keeps both sites under review on the synthetic case.

- On the same inputs, pin separate regions at the adhesive edge and spar seat. Record the member, physical coordinates, local frame, through-wall path and a fixed displacement probe. Track each region even if the global maximum moves.
- Run at least three local resolutions for C3D4 and straight-sided C3D10. Hold the load and physical footprint fixed. Record actual cells through thickness, mesh quality, displacement, sampled volume, RMS, volume-weighted P95, peak magnitude and peak coordinates. Compare the two successive changes independently.
- Reuse [local diagnostics](../src/anvil/fitted_adaptive.py). For this numerical benchmark, start with a proposed 5% change limit on each measured quantity across both steps. Flag a peak shift above one previous local median edge, fewer than 20 cells, poor quality or lack of increasing resolution. Use absolute tolerances for near-zero responses, chosen before running.

**Pass when** the report classifies both sites and explains every warning. An unresolved or singular peak stays under review even if the displacement converges. A test that deliberately moves the peak must fail the stability check. The 5% target is a proposed software study criterion. Physical tolerances require independent justification.

### AA · Separate discretization from connection assumptions

**Controlled comparisons implemented.** [Initial results](WING_REFERENCE.md#first-synthetic-shear-series) identify sensitivity to bond sampling and seat placement. Hold sizing open pending physical geometry and correlation.

- Vary bond sampling on a fixed mesh at fixed total stiffness. Then vary measured footprint, seat placement, through-wall resolution and support compliance one at a time. Identify which change moves the peak or changes the governing member.
- Compare force splits across the skin, spar and fasteners and deformation at the fixed sites. Cross-check a small, physically restrained case in [CalculiX](../src/anvil/fitted_crosscheck.py) where the connection formulation is supported. Record unsupported floating-pin or moving-mount comparisons explicitly.
- If the sharp edge remains singular, preserve its raw peak and document a physically motivated stress measure at a fixed distance or over a fixed area. Require independent justification before using that measure for strength.

**Pass when** each reported quantity has a convergence disposition and the dominant modeling uncertainty is identified. Hold any affected margin open until the joint geometry, mesh and physical evidence support it.

## Parallel engineering work

### AB · Joint and fixture measurements

**Software available.** [Freeze a signed fit and check an independent specimen](FIXTURE_CORRELATION.md). Physical calibration and correlation remain open until actual measurements are supplied.

Use the existing [coupon comparison](HELIX_INSTALLED_ASSEMBLY.md#joint-stiffness-comparison-n) and [sensor comparison](../src/anvil/fitted_validation.py). Choose one bonded and one mechanically fastened specimen. Record dimensions, layup, preload, material lot, temperature, fixture stiffness, load direction and instrument uncertainty. Separate fit specimens from check specimens. Freeze the fit before opening the checks.

Compare signed force versus travel, slip onset, displacement at both sites and root rotation. Publish residuals and the tested range. Test extrapolation, duplicate sensors, wrong axes and mismatched revisions. Keep manufactured readings in regression tests only. If measurements are missing, retain a sensitivity interval and mark the corresponding result **uncorrelated**.

### AC · Save the complete installed study

**Implemented in ANVIL's closed-file bridge.** [Installed study transfer](PORTABLE_STUDY.md) packages the solution and one selected review into portable project copies. Live document autosave remains a separate channel.

The versioned manifest references individual attachments. Tests move the original working folder away, open an older review in a new process and check unrelated documents, stale revisions, missing attachments and lost responses. The vibration and thermal tests restore editable controls and invalidate the original review after edits. The pressure test replays a saved audit with both original folders offline. Repeat the workflow with a distributed host package when available.

### AD · Reuse one material and load definition

**Shared inputs available.** [Study identities, quadratic substitutions and load accounts](SHARED_STUDIES.md) bind comparisons to the solved mesh. Physical modal and specimen comparisons remain open.

**Vibration.** [Installed sweeps and fixed-probe tracking](INSTALLED_VIBRATION.md) include a six-mesh comparison. The loaded modal basis now accepts frequency-dependent amplitude and phase, plus piecewise-linear time histories. The synthetic pulse peaked at 0.0057663 mm at 146 microseconds on both sampling grids. Repeat with measured input spectra, damping and an instrumented specimen.

**Thermal.** [Steady and transient conduction with incremental expansion](INSTALLED_HEAT.md) includes contact heat flow, convection, radiation and temperature tables for conductivity, heat capacity and expansion. The retained Elmer 26.2 composite wall and ANVIL agreed within 1.011 × 10⁻⁸ K and transferred 7.272727 W. On a separate convection slab, both tetrahedral orders and an independent CalculiX 2.23 run reproduced the analytic 310 K and 320 K face temperatures. Run the prepared slab in Elmer 26.2, check mesh sensitivity and compare measured transient temperatures.

1. Start with restrained gravity, applied forces, equipment loads, acceleration and mount events. Add a separate free-flight inertia-relief check. Balance all six components and preserve the applied and balancing loads separately.
2. Bind the material ID, revision, density, elastic constants, units, axes and applicable evidence to each member. Rebuild the baseline when material or mass changes. Extend installed substitutions beyond C3D4 only after comparing the isotropic limit and a known laminate coupon.
3. For the same baseline, compare static deflection, frequencies, participating mass and elastic buckling across meshes. Track mode shapes when their order changes. Use an independent fixture or modal test for physical comparison.
4. Keep signed ply limits, allowable provenance and measured S–N ranges with each screening result. Refuse extrapolation or mismatched revisions. Report missing data and per-case governing locations instead of creating a combined state from unrelated extrema.

**Pass when** editing a mass, joint or material invalidates every affected result and no unrelated result. Report solver agreement, mesh sensitivity and specimen agreement separately.

## Pressure and coupling

### AE · Test transfer before requesting more CFD

**Manufactured checks available.** [Linked source selection and pressure audit](INSTALLED_PRESSURE.md) cover both element orders, both differential signs and offline project replay. Repeat with reviewed aircraft geometry and accepted CFD evidence.

- First exercise uniform pressure, an analytic pressure gradient and a manufactured wall on matching and nonmatching meshes. Test opposing pressure, reversed normals, incorrect units, gaps, overlapping markers and incomplete coverage. Check all force and moment components and virtual work about a recorded origin.
- Then use a pinned WHISPER export and the matching reader. Verify the producer's release checks, source identity, marker coverage, structural targets and projection distances. Reject stale, partial or mixed-flight evidence. Compare the pressure-only and mechanical-only cases with their linear superposition on the same supported baseline.
- In VALINOR, test the current solid pressure dialog and the installed-assembly evidence picker separately. Add an explicit handoff to the installed study if it is missing. Reopen from a captured bundle with the original CFD job offline. Test source replacement after preview.

**Pass when** both routes either reproduce the intended result or give a specific reason to stop. A coefficient summary alone cannot supply a wall pressure field. Preserve the original mechanical case.

### AF · Accept a flight envelope

Use [retained comparisons](FLIGHT_COMPARISON.md) to separate flight conditions from mesh changes. Bind each result to the matching HELIX exterior, flow condition, axes, reference pressure and structural configuration. Begin with one reviewed condition. Vary the structural mesh at fixed flow, then vary the CFD mesh and domain at fixed structure. Investigate lateral force sign, symmetry, wall force and moment closure and sensitivity of both root sites. Apply absolute checks near zero. Document the pressure-only contribution separately from other aerodynamic loads.

Expand the campaign only after the reference condition passes the agreed checks. Preserve the governing case per quantity and location. Require separate verified evidence for each solver route. A new run is needed only when suitable retained results are unavailable or the design or condition changes.

### AG · Decide on two-way coupling

Compare predicted deflection with the geometry and flow sensitivity of the design. If feedback could change the engineering decision, reproduce the [single-window preCICE benchmark](WHISPER_TWO_WAY_COUPLING.md) on Linux and the [general quasi-static fixture](general-fsi.md) on a supported native stack. Verify rollback, failed convergence, cancellation, replay, load balance and displacement residuals. Compare one-way and coupled solutions on a tractable case before attempting representative geometry. Treat transient aeroelasticity, flutter and progressive damage as separate future validation programs.

## Delivery rule

Each pull request should include a reproducible input or generator, one positive result, a rejection case, the environment used and the remaining limits. Keep evidence for mechanics, transfer, solver execution and physical correlation distinct. Update this plan as each gate closes. The [older build pathway](BUILD_PATHWAY.md) and [October roadmap](ROADMAP_2026-10-28.md) remain historical references.
