# Structural load path

For all fitted parts in a STEP kit, use [HELIX installed assembly](HELIX_INSTALLED_ASSEMBLY.md).

Open **More → Loads and CFD → Structural load path**. This separate study keeps the active solid model and its assignments intact.

## Run the reference panel

1. Choose **Tapered wing panel**. Keep the defaults for a 0.4 m span, 160 mm root chord, 120 mm tip chord and 500 Pa on `upper_wall`. The example uses 70 GPa isotropic bodies and a Poisson ratio of 0.30. These values are illustrative.
2. Select **Preview load path**. The translucent skins share complete quadratic faces with a central web. The root fitting meets the middle of the web end. Only the rear face of the fitting is fixed. Red arrows show resultant directions at the displayed wall centers. They do not show the center of pressure or the force magnitude.
3. Check the route, names, material properties, wall forces and moment origin. This panel has 0.056 m² of exposed upper skin. The expected vertical load is −28 N and the expected reaction at the fitting is +28 N.
4. Select **Run CalculiX**. After verified replay, inspect the forces entering each component and the reactions. **Bonds and stresses** opens per-body values, the two sides of each interface, stress fields, the 3D view and exports.
5. Use **Reopen study** with the outer `airframe-path-*` folder. ANVIL rereads the unloaded assembly, loads, any captured pressure sources and the native result. It rebuilds the forces and checks the transfer audit and submitted assembly. Review leaves the setup fields unchanged.

## Open a HELIX wing case

1. In HELIX Internal Structure (`../../../software/prism/docs/HELIX_INTERNAL_STRUCTURE.md` in OXCART),
   prepare the connections, materials and cases. Export **ANVIL STEP** or use
   the kit's original `structure.step`.
2. In **Structural load path**, choose **HELIX wing case**, then **Open HELIX
   STEP** or **Use inspected STEP**. Select the named case. The STEP includes
   a data record with part names, channel axes, study dimensions, pressure,
   accelerations, material cards and plan identity. A checksum covers geometry
   and record. Selecting a case pins the file bytes for the preview and solve.
3. Inspect the source part list, wall resultants, material assignments and
   restraint. Optionally select **Use named FOUNDRY cards**. In this mode only
   pins matching the selected HELIX source names override the embedded cards.
   For example, `Wing_Right_Skin` overrides both skins. The preview lists
   the affected analysis bodies. At least one pin must match when enabled.
4. Choose **Preview load path**, then **Run CalculiX**. Switching cases clears
   the preview. **Reopen study** independently verifies the retained solve.
   Use the original HELIX file for edits. A modified STEP requires reselection
   or a fresh export.

The selected web sets the span axis. Widths use the nearest HELIX section chords
projected normal to the web, with a linear taper and the smaller web end height.
The analysis uses flat skins centred around the web. Two separate rib halves at
the selected station meet the middle half of the web, clear of skin bonds.
The six bodies share five ideal bonded interfaces. A transverse fitting takes
the fuselage skin material, joins the web end and is restrained at its inboard
face. This substitutes a simplified restraint for the fitted wing-root joint.
The other stations, sleeve and stock, direct rib-to-skin paths, local fasteners,
adhesive compliance, through holes and the rest of the aircraft are omitted.
Use the model for load-path review. Joint strength requires a separate model.

Pressure acts inward on each selected wall in Pa. Body loads use each part's
density and gravity minus frame acceleration in global XYZ. The HELIX study
uses the CalculiX SPOOLES solver and ANVIL's printed displacement rounding
intervals for thin cells. The raw displacement discrepancy is retained.
The existing equilibrium limits still apply.

## Use project data

| Input | What to supply |
| --- | --- |
| HELIX | Inspect a structural STEP carrying the [component records from #1139](https://github.com/Project-Oxcart/Project-Oxcart/pull/1139). Select an installed spar axis. Check which endpoint is the root and reverse it if needed. The original STEP digest is checked again during preparation. |
| Section geometry | Enter the actual panel dimensions in millimeters and coordinates in meters. The axis locates the center of the **idealized web**. The up vector sets its plane. The panel uses flat skins, linear chord taper, a constant clear height and a rectangular web. A tube, its bore, airfoil curvature and joints require their own prepared model. |
| FOUNDRY | Pin named component cards using the exact names shown in preview. The generated names are `upper_skin`, `lower_skin`, `main_spar` (or the selected HELIX key) and `root_fitting`. Selecting **Use named FOUNDRY cards** requires all supplied names to match. Check the preview for default materials on unpinned panel bodies. |
| WHISPER | Select a retained run or verified pressure bundle for the chosen skin region. A raw run needs a marker and opposing pressure. A bundle retains its own settings. The source must cover the selected structural region in the same frame. A whole-aircraft pressure field cannot be applied directly to only one local panel. |
| Second skin | Enable **Load a second skin**. Use a separate, non-overlapping region. Uniform pressure follows each face's inward direction. For CFD use distinct markers from one run with matching pressure and frame references. Leave the second folder blank to reuse the raw run or select the other captured bundle. |
| Combined loads | Enter global gravity and frame acceleration in m/s². Each body contributes its own consistent mass times gravity minus frame acceleration. Point forces use newtons and a zero-based free node outside bonded faces. |

Changes invalidate the preview. A solve recaptures the evidence and compares the complete case digest with the preview. If the run, source STEP, assembly, material assignment or load changed, review the updated inputs before starting a new solve.

## Use a prepared aircraft assembly

Choose **Prepared bonded assembly** and select an unloaded `BondedAssemblyCase` JSON request. Specify exact spar names, internal mount names and the exposed skin face region. Prepared assemblies retain their own material definitions unless a matching card replaces them. Applying acceleration to a prepared model requires density cards for every body.

The existing C3D10 assembly contract requires conforming faces, unique body ownership and explicitly named shared-node bonds. There can be two to eight bodies and up to seven bonds in the base solver. The load-path workflow requires at least three distinct roles. It rejects intersecting joints, supports on interfaces, pressure regions touching joints, supports outside the named mounts and direct skin-to-mount routes that bypass the specified spars. Additional internal bodies can transmit load through the declared bonds.

At each shared node the solver receives one net external force. ANVIL retains each side's mass contribution and removes it from that body's stress-integrated nodal force before evaluating the interface. It checks equal and opposite bond forces, per-body equilibrium and global consistency with the existing relative limit of 0.0002. The interface results are force and moment resultants. This static linear model assumes perfect bonds and does not predict slip, fastener failure, adhesive failure, buckling or composite failure.

## Local evidence

- The WILLOW example had 52 named parts, 97 measured interfaces and three
  spar channels. The right pressure and gravity case applied −49.26254 N in Z
  and recovered +49.26276 N at the fitting. The left reverse pressure case
  applied +56.59372 N and recovered −56.59425 N. Each reduced model had
  1,392 quadratic tetrahedra. Both CalculiX 2.23 studies reopened successfully.
  These checks use illustrative material cards and loads. They establish
  transfer and equilibrium only.

- The 732-element tapered panel under 500 Pa transmitted approximately −28 N through the upper skin joint and web-to-fitting joint. The mount reaction was +28.000016 N.
- A retained 625-sample WHISPER patch mapped to a matching one-square-meter reference skin. Combined with body acceleration and a point force, the vertical load was −1,564.990 N and the recovered reaction was +1,564.989 N. The saved case replayed successfully.
- A separate Qt run used the inspected HELIX `Spar_2_Right` axis, a test material pin, two uniform skin pressures, gravity and frame acceleration. Both the solve and reopening passed. This verifies the axis handoff and idealized panel behavior.

The full-aircraft acceptance item remains open in the [workflow checklist](WHISPER_LOADS_TRACKER.md). It requires a reviewed airframe assembly, matching flight-case wall data, verified mount conditions and mesh convergence.
