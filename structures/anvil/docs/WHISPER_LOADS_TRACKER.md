# ANVIL one-way aircraft loads

For VALINOR and the current distinction between mechanical work, saved pressure and live CFD, use the [dependency map](CAPABILITY_AUDIT_2026-12-30.md#whisper-dependencies) and [build plan](BUILD_PLAN.md). The checklist below records the original SKYFALL workflow.

Use this checklist to track the path from a retained WHISPER result and a HELIX structural export to a reviewed ANVIL load case. A check means the listed behavior was verified locally. Shipping and full-aircraft qualification are separate checks below. Two-way preCICE coupling is deferred.

[ANVIL workspace PR #1141](https://github.com/Project-Oxcart/Project-Oxcart/pull/1141) covers the review panel, pressure preview, static load controls, structural import and material assignments. The producer and installer changes are linked below.

## What works and what remains

- [x] **1. Windows runtime** · [#1135](https://github.com/Project-Oxcart/Project-Oxcart/pull/1135) adds the WHISPER reader and owned-process dependency to the ANVIL environment. The repaired environment passed package checks, replayed a retained bundle and a Windows capsule, and completed a CalculiX pressure patch with a −1,000 N resultant.
- [x] **2. Current CFD result** · Mesh and Loads and CFD read the current SKYFALL pressure handoff. The panel shows the run, Mach, angle of attack, altitude when recorded and convergence status for supported WHISPER cases. It reports unavailable fields and rejects stale geometry. Selecting a result never starts a solve.
- [x] **3. Pressure in the main viewport** · A verified preview displays gauge pressure in Pa on the reference wall before structural analysis. It leaves the active case unchanged. The retained Vulcan case displayed on a 135,712-node model at Mach 0.3, 3° and 0 m.
- [x] **4. Combined static loads** · After confirmation, the Vulcan preview supplied 84,880 nodal force entries. Gravity, frame acceleration and point forces can be added to a restrained static case. Local checks cover mass, force, moment, sign, cancellation, changed sources and rejected inputs.
- [x] **5. Structural identity** · [#1139](https://github.com/Project-Oxcart/Project-Oxcart/pull/1139) carries named HELIX bodies and spar channels in the structural STEP. ANVIL verifies the STEP digest and unique volume and centroid matches. Gmsh read back 11 bodies and three channels on a test aircraft. Ambiguous matches receive no automatic assignment.
- [x] **6. Component materials** · FOUNDRY can pin isotropic card revisions to exact component keys. ANVIL applies a selected body’s modulus, Poisson ratio and density. A prepared bonded assembly can also accept matching assignments after confirmation. Tests verify serialized pins, changed body selection and the resulting solver deck.
- [x] **7. Slipstream reader** · [#1138](https://github.com/Project-Oxcart/Project-Oxcart/pull/1138) adds an experimental steady OpenFOAM reader. A manufactured sealed wall passed the actual reviewer, packet replay and ANVIL transfer. The expected 1 N force and signed 0.25 N·m moments were recovered. See the [frame and evidence requirements](https://github.com/Project-Oxcart/Project-Oxcart/blob/270e2392d69577a0ecfb3cd9ded3909916f9f7c6/aero/whisper/SLIPSTREAM_ANVIL.md).

## Operator walkthrough

1. Use **HELIX** to export the structural geometry for ANVIL. Run **WHISPER** on the matching external geometry and retain the evidence. In ANVIL, check the linked run and geometry revision under **Mesh**.
2. Choose the structure deliberately. **Exchange → Prepare solid from CFD wall** creates a filled homogeneous test volume. For actual components, inspect the HELIX STEP and choose a body. An existing bonded assembly needs its own meshes, restraints and interfaces. The wall mesher cannot infer skin thickness, ribs, cavities or joints.
3. For a named body, copy the displayed key into **FOUNDRY → ANVIL → Named component**. Return to ANVIL, select the matching mesh, apply the card in **Setup** and define restraints. A component outside the pressure surface needs an explicit structural load path.
4. In **More → Loads and CFD → Pressure**, select **Use current WHISPER result** or choose a retained source. Confirm the marker, opposing pressure, material, supports and mapping. Choose **Preview verified CFD loads** and review the transfer audit. Select **View pressure on aircraft** to inspect the field.
5. For a pressure-only study, use **Run CalculiX** in the pressure dialog. For combined loads, **Use mapped forces** replaces the active material, supports and loads after confirmation. This creates a static snapshot. Refresh and reapply when the CFD run changes. Add any required acceleration or point forces, then use **Solve**.

## Remaining acceptance checks

- [ ] **Installed suite** · Build a fresh Windows installation from the merged revisions. Open a saved project and perform a live HELIX handoff. Replace the WHISPER run, verify the panel updates and confirm a stale preview cannot be applied.
- [x] **Connected panel load path** · [Structural load path](STRUCTURAL_LOAD_PATH.md) connects upper and lower skins to a spar web and restrained internal fitting. Checked pressure transfer, consistent body acceleration, reactions, joint forces and archive replay. A separate panel run used an inspected HELIX axis and a named test material.
- [ ] **Full aircraft acceptance** · Use the prepared assembly mode with a reviewed whole-airframe mesh, physical joints and mount conditions. Map matching WHISPER walls, check the balances and mesh convergence, then reopen the combined case. The panel builder uses an idealized web and flat skins.
- [ ] **Slipstream aircraft run** · Replay a completed retained full-model case with an independently checked transform, pressure reference, terminal wall sample and native pressure drag. Check all force and moment components on the ANVIL side. Record the evidence size and review outcome before promoting the draft.
- [ ] **Delivery** · Merge the reviewed PRs and record the installed revision and acceptance results here. Keep failed or unverified cases open.

## Local regression record

| Check | Result |
| --- | --- |
| Windows installer | 72 tests and 2 subtests passed |
| ANVIL load authoring, Qt lifecycle, pressure, shared surface, CAD and materials | 82 tests passed |
| SKYFALL material pins, native assignments and reactive ANVIL | 26 tests passed across the relevant app runtimes |
| HELIX spars and STEP round trip | 11 tests passed |
| WHISPER Windows capsules and Slipstream reader | 16 tests passed |

A manufactured unit tetrahedron also completed two native CalculiX runs. The first replayed the sealed Slipstream packet through the shared quadratic surface transfer. The second combined those mapped forces with gravity, frame acceleration and a point force. Both archives passed verification on reopen. The combined archive retained the exact submitted nodal forces.

The Vulcan preview used retained CFD evidence and a simulated host handoff in the real Qt/VTK workbench. The native pressure-patch solve, structural export and manufactured Slipstream case were separate checks. These results establish software behavior for those cases. They do not qualify an aircraft structure.
