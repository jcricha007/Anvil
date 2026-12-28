# Rectangular coupon preflight

Pin **Structural ply (3D solid)** in FOUNDRY to each Coreweave zone/ply
identifier. Supply density and all nine sourced engineering constants in
SI. The importer checks normalized reciprocal compliance and uses the same
revision for the in-plane projection. Save the planar frame and schedule.

Create setup.json with every field explicit, for example

```json
{"representative":true,"length_m":0.0508,"width_m":0.0254,
 "nx":4,"ny":2,"through":1,"tip_force_n":[10,0,0],"top_pressure_pa":0}
```

Run `python -m anvil.coreweave_coupon panel.cwgeom Skin setup.json`
in the Anvil runtime with Coreweave installed. Check the estimate,
one-based element ranges, ply axes, loads and dimensions. Coordinates
refer to the midsurface. The x=0 end is fixed. Positive pressure acts
down the local normal and the global end force is distributed uniformly.
No six-resultant conversion is assumed.

Direct mode requires complete coverage of the specified rectangle aligned
with the zone axes. Representative mode takes only the stack and frame,
anchored at the projected bounding-box corner. The triangular demo needs
representative mode and new sourced solid cards. Both modes use conforming
perfect bonding, 1–8 elements per ply, at most 32 plies and 2500 cells.

## Solve and replay

After inspecting preflight, repeat the same command with
`--solve runs --calculix PATH_TO_CCX` for CalculiX 2.23. Keep the entire
printed run directory, including coupon.json and panel.cwgeom. The checked
case name binds the setup, project bytes and zone. Open this directory in
Coreweave's Anvil review. The table shows six local stresses at one actual
point per ply selected by largest absolute component. All integration
points remain in the native archive. To compare against explicit 3D
allowables use Anvil Strength assessment with this layered_composite
directory and open the resulting assessment directory in Coreweave.
The selected point then maximizes utilization. Section envelopes exclude
coupons. Representative results refer only to the ideal coupon.

The synthetic axial check uses a 50.8 × 25.4 × 1 mm coupon, 10 N tip
force, 4 × 2 and 8 × 4 in-plane meshes, one cell per ply. Require mean
middle-half axial stress within 0.5% of force/area, mesh strain energies
within 2%, and relative force and work residuals below 0.0001.
