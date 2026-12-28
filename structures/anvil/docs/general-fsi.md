# Experimental 3D quasi-static fluid–structure coupling

The new `anvil.general_fsi_native` backend runs a steady Euler pressure / linear
C3D10 structural equilibrium on one connected three-dimensional interface.
It removes the planar interpolation restriction from the earlier clamped-patch
adapter. It does not implement transient dynamics, viscous traction, flutter,
contact, multiple independently moving interfaces, or full-aircraft qualification.
The existing Linux preCICE pair is unchanged. This backend uses the shared native
Windows process owner for SU2_CFD and SU2_DEF and ANVIL's existing owned CalculiX
adapter. It does not pretend that a Python callback is a native participant.

## WHISPER → ANVIL → WHISPER

The input is a verified WHISPER pressure bundle, including its captured native
source. Both supported source paths retain the original pressure release policy:

| WHISPER source | Trial CFD preparation | Replay requirement |
|---|---|---|
| Canonical run manifest | Same canonical case/recipe; new mesh hash | Original flow conditions and exactly regenerated configuration |
| Saved 3D / Transfer Windows capsule | Exact captured `inputs/case.cfg` bytes; new `mesh.su2` | Byte-identical configuration, original marker roles and confirmed SI frame |

Capsule trials use `execute_saved_case`, so WHISPER's normal closed configuration
admission, runtime probe, owned cleanup and immutable receipts remain in force.
No automatic conversion to a canonical recipe occurs. Pass `recipe=None` for
capsules. Both paths require steady, dimensional or supported canonical-scaled,
SI Euler pressure; RANS, unsteady runs and shear transfer fail the existing
pressure admission. Every trial must satisfy the captured convergence criteria.

Each solid boundary region supplies explicit C3D10 face connectivity. Its six-node
faces are subdivided into four triangles for interface geometry. The pressure
packet supplies stable CFD node IDs, ordered coordinates, triangles and a
solid-outward normal convention. Both participants use metres, newtons and the
SKYFALL body frame (+x aft, +y right, +z up). There is no guessed frame or unit
conversion. A single connected oriented patch is required; incompatible normals,
gaps and disconnected surfaces are rejected by `interface_transfer`.

The checked sparse operator maps displacements with `H` and nodal forces with
`H.T`. Affine reproduction and the transpose pairing support total force,
reference/current moment and virtual-work checks. Every native trial must pass
those checks. CFD pressure forces are reintegrated using current triangle areas
and normals. Boundary inversion and excessive mapped wall motion are rejected.

Coincident CFD points may be a subset of the structural boundary nodes. This is
still a discrete nodal coupling approximation: coarse corner-only forcing is not
a claim of exact quadratic pressure integration or mesh-converged accuracy.
Nonmatching interfaces require explicit `InterfaceTransferOptions` distance,
support-radius and surface-gap limits through the service/CLI. The initial editor
intentionally exposes the coincident-point path only.

## Trial state, convergence and native evidence

There is one equilibrium window, with constant displacement relaxation. Each
trial restores the same reference CFD mesh and structural case; SU2_DEF receives
absolute target coordinates `x_reference + H u`. Rejected trials remain in unique
iteration folders. Geometry never accumulates across rejected iterations. The
fresh steady CFD and linear structural solves require no transient restart state.

Acceptance requires displacement compatibility `||v-u||` and successive native
force convergence, each using an absolute plus relative bound. Successful process
exit is insufficient. Every native trial is replayed before publishing success:
WHISPER pressure gates, exact CFD settings, SU2_DEF input/reference/targets/output,
owned termination and runtime pins, transfer audit, CalculiX input binding and
independent mechanical checks. The complete bounded inventory is then retained.

`committed.json` deliberately records **both** the displacement `u` at which CFD
was evaluated and structural response `v`, together with their compatibility
residual. They agree within the declared tolerance; they are not represented as
one mathematically identical geometry. No physical time advancement is claimed.

Each run is single-use, with an exclusive lock. Cancellation and total deadline
apply to solver ownership and final replay/inventory, and the GUI waits for its
worker before closing. Failed, canceled or unconverged runs cannot reopen as
verified results. The archive is integrity evidence for a trusted local workflow,
not a cryptographic assertion against a hostile writer able to replace all files.

## Run and review

Use the `3D quasi-static FSI` editor to select a verified pressure bundle, a solid
case JSON, region and three executable paths. Prepare creates reviewable interface
evidence; Run explicitly starts native processes. Reopen replays existing evidence
without starting a solver. Incomplete drafts persist separately from results.

The service has the same sequence:

```python
from anvil.general_fsi_native import prepare_general_fsi, run_general_fsi, read_general_fsi_run
prepared = prepare_general_fsi(
    pressure_bundle, solid_case, None, {"region": "interface"}, fresh_directory,
    su2_cfd=selected_cfd, su2_def=selected_def, calculix=selected_ccx,
    transfer_options=None)  # Coincident points only; explicit bounds for nonmatching surfaces.
run_general_fsi(prepared, cancel_event=cancel)
read_general_fsi_run(prepared)
```

`python -m anvil.general_fsi_native prepare request.json fresh-directory`, `run`
and `inspect` expose equivalent actions. The request contains `pressure_bundle`,
`solid_case` (JSON path), `recipe` (JSON path or null), `settings`, `executables`
(`su2_cfd`, `su2_def`, `calculix`) and optional `transfer_options`.

On a provisioned Windows solver host, run:

```powershell
python structures/anvil/scripts/validate_general_fsi.py --output C:/runs/fsi-proof `
  --su2-cfd C:/solvers/SU2_CFD.exe --su2-def C:/solvers/SU2_DEF.exe `
  --calculix C:/solvers/ccx.exe --failure-checks
```

The default proof uses WHISPER's saved-capsule path and retains a non-default CFL
setting. `--source-mode canonical` checks the canonical path. The specimen has a
5 mm faceted crown, 24 C3D10 solid tetrahedra and eight fluid tetrahedra. It requires
nonzero deformation, nonzero pressure feedback, rejected iterations and independent
replay. Its coarse mesh is an integration test, not a physical design benchmark.
Set `ANVIL_GENERAL_FSI_REPLAY_DIR` to its `pair` folder to run the native archive
tamper/cancellation tests. The CI job covers portable contracts only.

## Retained native integration evidence

The 2026-12-09 review (`evidence/general-fsi-native-review.json` in OXCART) binds the tested
source bytes and native executable hashes to fresh Windows runs. Both source
paths passed native execution and independent replay of all 17 trials:

| Source path | Iterations / rejected trials | Structural displacement L2 norm | Pressure-feedback L2 norm |
|---|---:|---:|---:|
| Canonical WHISPER manifest | 17 / 16 | 5.8297143e-5 m | 1.28031357 Pa |
| Preserved WHISPER capsule | 17 / 16 | 5.8297143e-5 m | 1.28031357 Pa |

The capsule retained its non-default CFL value of 2.5 without recipe conversion.
Its owned CFD cancellation, total deadline, displacement cap and iteration cap
checks all rejected the run; canceled native ownership reported verified cleanup.
All 24 tests passed: 15 portable contracts, seven real native-archive mutation /
cancellation cases, and two Qt draft / close-lifecycle cases. The six archive
mutations were rehashed deliberately, so semantic replay had to reject them.

The final compatibility residual was 8.9151404e-10 m against a 1.5829714e-9 m
limit. The retained CFD geometry and structural response are still represented
separately, as described above. These results qualify this bounded native
integration fixture; they do not establish physical aircraft accuracy.

Before extending this to aircraft work, qualify nonmatching transfer on converged
CFD/FE meshes, a closed curved three-dimensional surface with less restrictive
supports, model-specific stiffness and material validity, coupling convergence
under stronger feedback, and the additional physics/participants needed by that
model. These are explicit remaining qualifications, not implied by the coarse
curved-patch pass.

## Primary design references

- [preCICE mapping constraints](https://precice.org/configuration-mapping):
  consistent displacement and conservative force mapping; the new backend uses
  its own explicitly paired operator and does not claim to execute preCICE.
- [preCICE implicit checkpoints](https://precice.org/docs/couple-your-code/step-by-step/implicit-coupling/):
  deterministic participant evaluation and restoring rejected iteration state.
- [SU2 8.5.0 configuration template](https://github.com/su2code/SU2/blob/v8.5.0/config_template.cfg):
  `SURFACE_FILE`, absolute surface target input and deformation configuration.
- [CalculiX documentation](https://www.dhondt.de/): linear C3D10 solver formulation;
  ANVIL independently rechecks the retained native solution.

Consulted 2026-12-09. No equation-of-state, pressure gate or structural acceptance
tolerance was weakened to obtain the native integration result.
