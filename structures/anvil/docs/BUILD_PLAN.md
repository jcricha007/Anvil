# ANVIL build plan

Updated 30 December 2026 · ANVIL 0.40.0 · [Capability audit and dependency map](CAPABILITY_AUDIT_2026-12-30.md)

**Local strength stays open.** With [finite transfer faces](FACE_TRANSFER.md), the last C3D10 shear refinement changed the adhesive peak by 2.90% and the spar-seat peak by 23.73%. The previous seat result changed by 29.18%. Doubling seat integration changed the new peak by only 0.034%. Obtain measured seat and bore geometry, washer clearance, joint stiffness and the bond footprint. Repeat both loads and compare measured strains before sizing from either site.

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
| AG | [Wall displacement return and slope sensitivity](FLIGHT_COMPARISON.md#screen-deformation-feedback) | Retained wall for sensitivity, live participant for CFD | Repeat the paired-solver benchmark and quantify the effect on the design |

The [installed studies](INSTALLED_ENGINEERING.md) share a reviewed baseline. A captured CFD job can be offline after capture. A pressure-loaded baseline still needs the matching reader for any study that replays it. Keep a separate purely mechanical case.

## Repeatable local checks

Use the workbench3d and test extras on Windows with Python 3.12. Run from the repository root. The [local check command](../scripts/Test-InstalledStudies.py) fails on a missing requested check, including a skipped dependency. The first command needs no adjacent application. Add any combination of integration switches when those readers and the [VALINOR bridge](../../../integration/valinor/README.md) are available. Set ANVIL_CALCULIX_EXECUTABLE to a local CalculiX 2.23 executable for the independent comparison during the series.

~~~powershell
python structures/anvil/scripts/Test-InstalledStudies.py
python structures/anvil/scripts/Test-InstalledStudies.py --valinor --whisper --foundry
~~~

Repeat after any change to the solver, study inputs, pressure reader or project packaging. Run the [standalone and host checks](../../../README.md#local-checks) separately. The engineering test package runs locally. Distribution to an installed host and physical correlation are separate checks.

### Original Z–AD verification at 4e7d11a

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
