# WHISPER pressure loads in ANVIL through SKYFALL

Updated December 9, 2026. The verified pressure workflow connects to SKYFALL's
shared design and captured-job lifecycle. See the
[current capability index](CURRENT_CAPABILITIES.md) for the completed follow-on
workflows, combined draft acceptance and remaining engineering scope.

## Working sequence

1. Complete a linked WHISPER run and generate or restore ANVIL's structural
   volume mesh for the same HELIX geometry.
2. Open ANVIL's CFD pressure workflow. When available, the current WHISPER result
   is selected automatically. **Use current WHISPER result** explicitly selects
   the latest available linked run. The source note identifies its job and design.
3. Choose the CFD wall marker, opposing pressure, material, restraints, structural
   target and transfer method. Preview verifies the retained CFD evidence and
   displays gauge pressure, transferred force/moment and mapping diagnostics.
4. Run CalculiX and view the checked result in ANVIL. The job records the selected
   WHISPER identity, pressure hash and structural input hash. SKYFALL can then
   distinguish a result from a newer CFD run on otherwise unchanged geometry.

SKYFALL does not offer a source while WHISPER is running, blocked, missing retained
evidence or out of date for the shared geometry/flight/reference inputs. A
completed process is only a candidate: ANVIL still checks convergence and the
pressure-transfer contract before a structural solve. Independently selected
folders remain available; they are not silently replaced by future WHISPER runs.

## What crosses the application boundary

| Stage | Data and responsibility |
|---|---|
| SKYFALL source selection | A small `pressure-source.json` in the native mailbox: job ID, captured design revision/domain hashes, retained evidence path, or an unavailable reason. It does not contain pressure arrays or start a solver. |
| WHISPER pressure capture | Retained Windows capsule, canonical steady SI Euler run, or verified pressure bundle is replayed. The selected wall becomes SI coordinates, oriented triangles, absolute pressure samples and an explicit opposing pressure. |
| ANVIL preview | Gauge pressure is absolute minus opposing pressure. Positive pressure acts inward using solid-outward normals. Planar quadratic, bounded projected and shared-boundary quadratic mappings retain their existing scope and checks. |
| Structural solve | The verified snapshot becomes structural loads on the selected volume mesh. Preview input and pressure hashes are checked before native execution. |
| Retained result | The coupling archive keeps CFD evidence, transfer diagnostics and the checked structural solve. SKYFALL records the exact upstream job captured for preview. |

The host publishes source metadata independently of its queued update command, so
opening the pressure dialog does not overwrite pending geometry or solver work.
Standalone ANVIL retains its folder-driven workflow and has no required SKYFALL
import.

## Revision and cancellation behavior

- A newer WHISPER result cannot relabel an in-progress preview or solve. The old
  study retains its selected upstream identity and becomes pending for update.
- If flight/reference settings changed without changing the structural geometry,
  the pressure study still records the CFD revision that supplied its loads.
- A model edit during the solve is reported as unsuccessful to SKYFALL even if
  the native solver completed; completed files remain available for explicit review.
- A model edit between completion and **View result in ANVIL** prevents that
  result from overwriting the current workspace.
- A failed independently sourced attempt cannot remove the WHISPER dependency
  from the previous successful linked result.
- Historical source identities are not guessed from the latest recipe or a
  coincident folder path. Existing recorded upstream identities remain intact.

## Validation

The Windows pressure/transfer regression batch passed **79 tests**, including
the real Qt pressure dialog with controlled worker completions. Native handoff
tests additionally exercise unavailable sources, mismatched geometry, immutable
job capture, subsequent CFD completion, saved graph replay and failed attempts.
The final combined coupling/host regression set passed **150 tests, 4 skipped**;
the skips are POSIX process-ownership checks reserved for Linux. This is the
expanded coupling CI selection, run locally with the native desktop dependencies.
Counts overlap and should not be summed. A broader widget run reproduced a Tcl
initialization failure after earlier Tk tests; the affected host-notice test
passed in its own interpreter. A clean full-suite pass is not claimed.

A fresh SU2 8.5 / Gmsh 4.15.2 / CalculiX 2.23 pressure-patch acceptance passed:

| Quantity | Result |
|---|---:|
| CFD surface samples | 625 |
| Structural nodes / C3D10 elements | 322 / 137 |
| Net transferred force | (0, 0, -1000) N |
| Expected mean normal displacement | -1.000000e-5 m |
| Calculated mean normal displacement | -1.004804e-5 m |
| Relative displacement error | 0.4804% (2% acceptance limit) |

The uniform-flow fixture explicitly enables the existing initially-converged
policy; it requires absolute equation residuals and other convergence checks
because residual drop is inappropriate for a run starting near roundoff.

A separate live Qt probe passed source selection, verified preview, a fresh
CalculiX solve, result loading and preserved SKYFALL linkage using that real SU2
run. Its shared design identity describes the pressure-patch test, not an aircraft.
Evidence is retained at `C:/workspace/anvil-handoff-native-pressure` and
`C:/workspace/anvil-handoff-desktop-live` on the validation PC.

The existing `software/skyfall/scripts/validate_reactive_pressure.py` acceptance
now uses the host source contract and checks every upstream ID and pressure hash.
All three live Windows-capsule/Qt/native FEA cycles passed at
`C:/workspace/anvil-handoff-reactive-live`:

| Cycle | Behavior checked | Displacement error |
|---|---|---:|
| Initial study | Select the shared CFD capsule and solve | 1.4692% |
| Geometry change | Remesh, restore named restraints, transfer new CFD loads | 1.5657% |
| Flight/material change | Reuse mesh, retain doubled Young modulus, use new CFD | 1.5657% |

Each cycle is below the existing 2% criterion. Earlier retained inputs were
unchanged, and the final cycle produced half the displacement when the modulus
doubled. These cycles use a STEP-meshed patch and are separate from the procedural
patch result in the preceding table.

## Completed follow-on work and remaining scope

1. The direct Vulcan CAD/volume-mesh defect is resolved; see
   [native CAD acceptance](VULCAN_CAD_ACCEPTANCE.md). The linked aircraft CFD
   workflow now uses a separately generated volume inside its verified closed
   CFD wall. Live Qt solve/material-rerun acceptance passed all eleven structural
   checks at 70 and 140 GPa; see [aircraft pressure workflow](AIRCRAFT_PRESSURE_WORKFLOW.md).
   The filled homogeneous fixture still does not establish aircraft strength or
   CFD/structural mesh independence.
2. [Reusable campaigns](PRESSURE_CAMPAIGNS.md) now author and sequentially solve
   2–16 existing WHISPER pressure cases on a common structural mesh, retain
   portable evidence and compare [governing envelopes](PRESSURE_CASE_ENVELOPES.md).
   WHISPER remains responsible for generating the underlying CFD flight cases.
3. [Planar isotropic shell panels](SHELL_PANEL_ACCEPTANCE.md) and
   [orthotropic laminate sections](COMPOSITE_LAMINATES.md) now have authoring,
   replay and independent benchmarks. Joined/curved aircraft shells, native
   layered-shell FE, realistic internal structure and strength qualification
   remain separate work.
4. [Pressure load histories](PRESSURE_LOAD_HISTORIES.md) bind the verified fixed
   force pattern to nonlinear elastic ramps or prescribed forced modal histories.
   Physical transient CFD and pressure following deformation remain outside that
   scope. The original pressure dialog remains one-way linear-static solids.
5. Shared draft snapshots (`../../../software/skyfall/docs/ANVIL_TOOL_DOCUMENTS.md` in OXCART)
   preserve all five editors through SKYFALL save/reopen, including incomplete
   inputs. Flight-condition tracking (`../../../software/skyfall/docs/HELIX_CFD_FLIGHT_CONDITIONS.md` in OXCART)
   now follows actual HELIX angle/altitude fields and retains manual overrides and
   historical job identities. Drafts do not embed or promote completed evidence.
6. Qualify broader shear/thermal transfer and general aircraft FSI separately.
   The existing small preCICE benchmark does not establish that broader scope.

No caps, geometry validity checks, mapping tolerances or solver acceptance limits
were relaxed. The validation counts above describe their original focused runs;
they are not a current full-suite claim. Runtime-isolation/export validation
continues separately; see the [current status](CURRENT_CAPABILITIES.md).
