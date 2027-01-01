# WHISPER to installed structural loads

## Choose a source

1. Keep a separate mechanical case. Generate the linked HELIX volume in mm. Send the completed WHISPER result to that design in VALINOR. The solid pressure dialog receives the captured source.
2. For a paired HELIX structural assembly, keep the linked source unchanged, close the solid dialog and select **HELIX installed assembly → Use linked WHISPER flight**. Select the actual wall names, opposing pressure in Pa, structural targets, maximum gap and normal tolerance. Preview and inspect the load paths before solving.
3. A STEP alone does not provide the installed members and connections. For a separate kit or independent evidence use **Choose WHISPER source** and verify the physical pairing yourself. Manual evidence is labeled separately. The existing SKYFALL source path remains supported.

The linked path checks the same mesh instance, units, clean geometry, STEP and companion fingerprints, selected run metadata and evidence receipt on reuse. Regenerating the mesh or changing the source requires another selection. The receipt check supplements the [reader and capture workflow](../src/anvil/fitted_flight.py). Preview copies and validates the solver evidence. The solver replays that captured bundle. Moving the original job offline after capture is supported for retained studies. Opening a captured solution still needs its matching WHISPER reader.

## Sealed OpenFOAM histories

ANVIL now checks the [sealed histories](../src/anvil/whisper_guard.py) at capture and replay across structural pressure workflows. The WHISPER release checks still apply. A Slipstream source needs a single identified coefficient history and a single force history. Every stored row must match the declared columns and contain finite values. Times must increase strictly within each history. The last force, coefficient and sampled wall times must match. An incomplete live write, concatenated restart or ambiguous segment stops the transfer. Keep original evidence unchanged and produce a clean completed run for comparison.

The manufactured closed-wall check uses the WHISPER Slipstream reader and a linear pressure gradient over a 10 mm right tetrahedron. The SU2 checks use the owned-run reader and a nonmatching wing cap. Each exercises both element orders. The fixtures establish the SI sign, moment, reaction, capture and replay contracts. They cannot establish aerodynamic accuracy or replace independent solver verification.

## Check the loaded footprint

For an axis-aligned planar wall, declare one rectangle per marker. Coordinates are
in installed mm, with the normal axis removed from XYZ. This checks the 8 by 14 mm wing cap.

~~~json
{"interface":{"member":"Skin","normal":"+Z","plane_mm":4,"lower_mm":[-4,0],"upper_mm":[4,14]}}
~~~

Set a smaller rectangle only for an intentional patch. ANVIL checks winding, member,
planarity, non-overlap, bounds and area. The default fractional tolerance is 0.00001.
Leave the map empty for legacy or curved packets. Those loads remain usable for screening
and the preview marks their area as unverified. Repeated identical triangles are refused
even with different point IDs. General curved coverage still requires independent inspection.

## Audit a solved assembly

Use **Studies → WHISPER load audit** for a restrained, linear solution containing pressure. The [audit](../src/anvil/fitted_pressure_review.py) rechecks each pressure packet, integrates the mechanical loads separately and solves each contribution using the same stiffness and supports. It compares the summed nodal loads, nodal displacement vectors and six reaction components with the original solution. Zero mechanical contribution is permitted. Free-flight cases retain their separate inertia-relief workflow.

Inspect marker areas, source and mapped wrenches, coverage, gap, normal alignment and virtual work. Reaction checks use absolute nodal load scales to avoid dividing by a near-zero resultant. The three viewport layers give peak motion per member. Peaks can occur at different nodes and cannot be added as scalars. Save the selected audit with the [portable study](PORTABLE_STUDY.md) for offline replay.

## Reproduce the bridge checks

After reviewing a single case, use [flight comparisons and wall feedback](FLIGHT_COMPARISON.md) to isolate structural refinement, fluid wall refinement and declared operating conditions. The wall sensitivity study accepts one marker and an assumed pressure slope. It keeps the original one-way result intact.

Use the workbench environment with the matching WHISPER and owned-process packages on the Python path. Tests on Windows used the [WHISPER reader at ff64ca4](https://github.com/jcricha007/Whisper/tree/ff64ca4570e04ac484a247f49237d4ccd5eeb6d8). Run from the repository root with the VALINOR bridge built for the project tests.

~~~powershell
$env:ANVIL_QT_TEST = '1'
python -m pytest -q -ra structures/anvil/tests/test_fitted_bridge.py structures/anvil/tests/test_fitted_flight.py structures/anvil/tests/test_wing_pressure.py structures/anvil/tests/test_valinor_study.py
~~~

The [manufactured cap](../tests/test_wing_pressure.py) uses two fluid tetrahedra above the full 8 × 14 mm synthetic skin. Gauge pressure varies linearly from 1 to 2 kPa outboard. The opposing pressure is 101325 Pa. About the installed origin, the cap applies −0.168 N in Z and −0.001306667 N m about X. With the +1 N mechanical load at 13 mm the support reacts at −0.832 N and −0.011693333 N m. Reversing the differential reverses the pressure contribution. Both load directions pass on C3D4 and straight C3D10, including after the original run is moved.

The regression creates synthetic producer records. It tests transfer, replay and structural response. No solver was run to predict a flow field. Acceptance of aircraft loads still requires reviewed CFD evidence on the matching aircraft, including the reference pressure, flight conditions, mesh and domain studies. This one-way path excludes viscous shear, heat flux and deformation feedback.
