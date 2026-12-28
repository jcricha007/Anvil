# Verified CFD pressure patterns in nonlinear and forced-response studies

ANVIL can capture a verified WHISPER-to-ANVIL pressure archive and use its mapped
nodal force pattern in the existing nonlinear elastic or forced modal solver.
The exact source CFD execution, pressure field, structural mesh, material and
restraints remain bound to the derived request and native result.

This is a **fixed reference-frame dead load**. A user-prescribed scalar ramp or
history multiplies the pressure-derived forces. The load does not rotate with a
deforming surface, and the history is not a time-resolved CFD solution. No
aeroelastic feedback, contact or follower-pressure capability is introduced.

## Workflow

Open **CFD pressure load histories**, choose a completed `one-way-*` pressure
archive and select one of:

- **Nonlinear elastic:** one positive reference-force multiplier and a monotonic
  proportional ramp. The load factor is pseudo-time, not physical time. The
  existing large-deformation equilibrium checks and increments remain in force.
- **Forced modal:** an explicit density, retained mode count, modal damping,
  uniform time spacing and list of scalar load factors. The existing initially
  resting, piecewise-linear history solver and energy/mode checks are retained.

Select **Verify source and preview** to independently replay the CFD/native
archive and inspect the scaled resultant force and moment. Then:

- **Save captured request** writes the full source snapshot and derived request
  without claiming that a new native analysis ran.
- **Run history** repeats the source pin check, captures its complete evidence,
  runs the existing native backend and independently replays the result.
- **Open retained history** checks the full captured source and request again.
  Its recipe repopulates the editor, allowing an explicit fresh preview/rerun.
- **Review native result** opens the existing nonlinear increment or physical-time
  forced-response review after rechecking the full wrapper. The active solid
  workspace is not replaced.

Edits invalidate the preview and run buttons. Close/cancel requests wait for the
active task; a late completed worker cannot repopulate a canceled review. Failed
or canceled executions retain their inputs/diagnostics but cannot reopen as a
verified pressure history. Native readers do not all support mid-read checkpoints;
cancellation is honored at the surrounding replay boundaries.

## Retained contract and project drafts

A `pressure-history-*` folder contains:

| Item | Purpose |
|---|---|
| `source/` | Bounded complete snapshot of the independently replayed one-way CFD/FEA archive |
| `recipe.json` | Settings, physical scope, source CFD run/execution identity, pressure hash and derived-request hash |
| `request.json` | Existing `SolidNonlinearRequest` or `ForcedDynamicsRequest`, rebuilt from the captured source on reopen |
| `history.json` | Atomic lifecycle record: prepared, running, verified, failed or canceled |
| `analysis/` | Checked native nonlinear or forced-response archive, present after native completion |

The source pin is relocation-stable: it binds the pressure transfer audit and
native static report, not the original folder path. Native result reports are
also pinned. Copying the complete history folder preserves its replay path.
Source evidence snapshots use the same bounded-copy helper as pressure campaigns.

The editor exposes `parent._anvil_tool_documents['pressure_history']` for SKYFALL
workspace persistence. This is a bounded raw-text draft, including unfinished
numeric edits. It does not contain a trusted preview or passed-result flag.
Source/output/executable paths in a draft are local references; a restored draft
always requires fresh verification and clearly reports unavailable source folders.
The complete retained history folder is the portable evidence, not those paths.

## Limits retained from the solvers

Material and supports are inherited unchanged from the verified pressure case;
unrelated nodal forces are not added. The original mapped pattern is converted
to explicit nodal dead forces. Nonlinear adapter settings remain elastic and
monotonic; this does not supply a plastic hardening curve.

Forced response still refuses loads on constrained DOFs, more than 20 retained
modes, more than 301 factor samples, more than 60,000 element-frames, durations
above 100 seconds and unsupported modal input. No loads are silently dropped and
no limits are raised. Mode-count, timestep and mesh convergence remain separate
requirements for an engineering conclusion. Sampled maxima are not guaranteed
between-sample peaks.

## Validation — December 9, 2026

The focused pressure-history, existing nonlinear and forced-dynamics regression
selection passed **80 tests** on Windows, including actual Qt draft restoration,
edits, late cancellation and close behavior. Tests cover source changes after
preview, tampered recipes/requests, false completion, constrained-load refusal,
source/output isolation and all existing history limits.

The native validation used the retained SU2 uniform-pressure patch with
322 nodes, 137 C3D10 elements, E=10 MPa, nu=0 and a 1 kPa gauge load. Each derived
run captured and replayed the full CFD-to-FEA source before native execution.

| Native check | Result |
|---|---:|
| Nonlinear elastic ramp | 10 accepted increments |
| Small-load nonlinear versus linear displacement | 0.016962% relative difference (0.1% criterion) |
| Forced modal history | 8 accepted physical-time frames, 6 modes |
| Maximum displacement audit | 1.4322e-6 relative |
| Maximum velocity audit | 1.4183e-6 relative |
| Maximum energy/work audit | 3.1617e-7 relative |
| Double-force displacement scaling error | 1.1132e-7 relative |
| Double-force velocity scaling error | 1.2369e-7 relative |
| Double-force stress scaling error | 1.2616e-7 relative |

These results qualify the source-bound adapter and existing retained-mode
numerical checks. Six modes and the short prescribed pulse are a software test,
not a converged physical pressure-response prediction. Fresh native runs and
reports are retained at `C:/workspace/anvil-pressure-history-acceptance` on the
validation PC. Repeat with `scripts/validate_pressure_histories.py` and the same
verified pressure-patch fixture.

Remaining capabilities are physical transient CFD histories, pressure following
large deformation, inertial relief, general aeroelastic feedback and separately
qualified shear/thermal transfer. None is inferred from these tests.
