# Guided CFD pressure load cases

Open the ANVIL 3D workbench, load or generate a volume mesh, then choose
**Exchange > CFD pressure load case / results**.

1. Select a completed canonical WHISPER run or an existing pressure bundle.
   For a run, enter its Euler wall marker and opposing pressure in Pa. Preview
   captures and replays the run before releasing pressures. A bundle retains
   its own marker/reference pressure, shown explicitly in the preview.
2. Name the new study, enter isotropic Young modulus and Poisson ratio, and
   retain active restraints or clamp one named surface region. Choose a
   pressure target region or the complete exterior. Existing loads remain in
   the original model; the new CFD study starts unloaded.
3. Enter explicit projection/normal/coverage tolerances. Preview shows the
   actual CFD gauge pressure over the structural mesh, total force/moment,
   mapping distances, normal angle and area discrepancy. It does not modify
   the active model. Material, support, source or mapping edits invalidate it.
4. Run CalculiX, then choose **View result in ANVIL**. The native source and
   structural archive are replayed before display. The source and case hashes
   are rechecked at launch, so a stale preview cannot start a solve.

Preview, solve and archive replay use background workers with cancellation and
late-result rejection. Closing a busy dialog requests cancellation before
destroying its renderer. Cancellation is checked during bounded surface topology,
spatial-index construction/search and final archive replay. Private native-source
preview evidence is retained only after a successful preview; failed or canceled
captures remove their incomplete private folder without touching supplied pressure
bundles. Failed solves retain their native inputs and logs.
**Open saved CFD-to-FEA result** recomputes the complete transfer and native
result checks without launching a solver. Reopening does not require an active
mesh or the original external source paths.

The main viewer adds **Undeformed outline** and **CFD pressure** toggles. CFD
pressures remain in undeformed reference coordinates. Structural contours
retain their physical values when changing the deformation display scale;
the caption shows the actual maximum displacement and scale. Nodal stress is
averaged; the existing unaveraged Gauss-point peak remains selectable.

This is pressure-only static analysis. Restraints must represent the chosen
test fixture; the form does not invent flight inertial relief, skin thickness,
spars, composite layups or allowable material strength. Combined archives
retain the complete study and source, independent of future SKYFALL project
reference integration.

Verification includes service-level model immutability and stale-input
rejection, actual Qt preview/rendering, edit invalidation, cancellation/close
and changed-workspace checks. Qt controller tests use controlled worker replies;
native Vulcan acceptance is recorded separately.
