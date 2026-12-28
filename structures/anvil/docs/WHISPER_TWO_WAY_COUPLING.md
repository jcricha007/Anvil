# Experimental WHISPER <-> ANVIL quasi-static coupling

This workflow couples native **SU2 8.5.0 and CalculiX 2.23 through preCICE
3.4.0**, following the one-way transfer in #509. The full Linux clamped-patch
integration benchmark now passes, including mesh motion, pressure feedback,
implicit rollback, independent equilibrium checks and solver-free archive
replay. It remains experimental and limited to the supported envelope below;
this benchmark does not establish mesh-converged aircraft aeroelastic accuracy.

## Implemented loop

1. Capture a released baseline pressure bundle, unloaded solid, explicit CFD
   recipe, settings and selected executable paths. Require the recipe to replay
   the baseline configuration and the entire structural interface perimeter to
   be clamped, including quadratic midnodes absent from a coarse CFD boundary.
2. Fluid participant reads solid displacement, maps it with H, then calls native
   SU2_DEF using absolute wall positions and the original reference volume mesh.
   The deformed tetrahedra must preserve topology/orientation, retain more than
   10% of their reference signed volume, reproduce wall motion within 1 nm,
   and keep every other CFD boundary's identity, topology and coordinates fixed.
3. Prepare and execute a new native SU2_CFD case on that mesh. Replay the
   residual/stability gates, reconstruct dimensional pressure, integrate it on
   the current surface, and return forces through H transpose.
4. Solid participant applies the exchanged forces to the original restrained
   C3D10 case, solves with native CalculiX 2.23, reopens its native archive and
   returns displacement only after the existing physical checks pass.
5. preCICE performs serial implicit iteration with constant relaxation. Both
   participants use the same solid interface coordinates; the conservative
   force and consistent displacement preCICE mappings are identity transfers.
   H handles the nonmatching CFD/FEA grids explicitly.
6. Restore checkpoint state on rejected iterations. Native evaluations always
   restart from their frozen reference inputs; iteration folders never rewind
   or overwrite diagnostic evidence. Only an accepted window enters the result.
7. Independently verify final force/displacement compatibility and replay the
   accepted native CFD pressure, geometry, configuration, solid deck and results.
   Reaching preCICE's iteration limit does not establish success.

This is **one equilibrium window**, not a physical transient. No structural
inertia, fluid time integration, flutter prediction, turbulent shear, thermal
loads, large deformation or curved reference-interface qualification is claimed.
The fluid volume must be a linear tetrahedral mesh; the solid is quadratic
C3D10. The reference interface must satisfy #509's coincident convex planar
patch restrictions. The default displacement cap is 0.1% of interface span,
with an absolute maximum configurable cap of 1%.

## Execution and retained evidence

Preparation is portable; paired execution is Linux-only. Install ANVIL with
its `coupling` and `gmsh` extras and WHISPER in the **same Python environment** as
preCICE/pyprecice 3.4.0. Select serial SU2_CFD and SU2_DEF 8.5.0 and CalculiX 2.23
using absolute Linux paths. A request file contains:

```json
{
  "pressure_bundle": "/work/pressure-packet",
  "solid_case": "/work/solid-case.json",
  "recipe": "/work/prepared/recipe.json",
  "settings": {
    "region": "zmax",
    "max_iterations": 30,
    "relative_tolerance": 0.00001,
    "relaxation": 0.5
  },
  "executables": {
    "su2_cfd": "/opt/su2/bin/SU2_CFD",
    "su2_def": "/opt/su2/bin/SU2_DEF",
    "calculix": "/opt/calculix/ccx"
  }
}
```

```bash
python -m anvil.fsi_coupling prepare request.json /work/fsi-pair
python -m anvil.fsi_coupling run /work/fsi-pair
python -m anvil.fsi_coupling inspect /work/fsi-pair
```

Each preparation is single-use and claimed atomically, so two supervisors cannot
launch the same package. Native executable hashes are pinned before
launch and checked during/after the run. The supervisor owns separate Linux
process groups for the participants; serial native solver children inherit
those groups. Peer failure, cancellation, wall-time or output budget failure
stops both groups. Defaults: 120 seconds per native solve, 1800 seconds overall,
1024 MiB overall retained output. Failures retain diagnostics and never receive
a successful run status. A cancellation already requested before launch starts
no workers. The shared WHISPER adapter accepts a trusted Python
process-runner callback for this ownership; its Windows raw-execution gate and
normal CLI behavior are unchanged.

Each participant retains `iteration-NNNN/`, the exchanged fields, native solver
archives and whether that iteration was accepted. `run.json` records the overall
outcome and final independently checked mismatches. `inspect` recomputes those
checks and the accepted native CFD/FEA results without launching any solver;
failed or canceled runs cannot reopen as verified. Successful execution is
still labeled experimental; it does not certify the aerodynamic model.

The CFD recipe optionally accepts `convergence_residual_log10`. The native
benchmark uses -12 and up to 5000 CFD iterations because the general density
stopping default (-8) can stop a deformed-mesh solve before dimensional energy
meets the release threshold. This controls solver stopping only: every equation
must still pass the unchanged independent release criteria. The recipe is
captured and replayed for every iteration.

## Verification completed, 2026-11-16

- 39 focused one-way/two-way tests passed locally; four POSIX ownership cases
  run separately in Linux CI. These cover replay, conservative transfer, moving normals,
  clamped-perimeter admission, input drift, checkpoint/rollback, iteration limits,
  failed/nonfinite solver fields, false convergence, duplicate launch admission,
  invalid mesh motion and the complete quadratic perimeter. Linux CI also
  exercises real OS process-group cleanup for failure, cancellation and timeout.
- Existing preCICE reference regression: 15 passed.
- Native Windows SU2_DEF 8.5.0 component: moved the interior wall vertex by
  -0.1 mm and -0.2 mm while holding its perimeter and the farfield fixed.
  Maximum requested-position error was 0 m; minimum volume ratios were 1.0001
  and 1.0002. Repeating the first motion from the reference mesh reproduced
  the same output bytes, demonstrating that rejected iterations need not
  accumulate mesh deformation.
- Full native preCICE/CFD/FEA pair: **passed in Linux CI**. The first successful
  [native run](https://github.com/Project-Oxcart/Project-Oxcart/actions/runs/44023087500)
  completed 18 iterations, with 17 rollbacks per participant. Displacement field
  norm was 1.60957683e-4 m; pressure feedback norm was 1.86360930 Pa. Final force
  mismatch was 0 N and displacement mismatch 1.23174613e-9 m, below its
  2.60958915e-9 m limit. These are discrete field norms, not maximum displacement
  or a pressure accuracy estimate.
- [Complete native acceptance including all four failure checks](https://github.com/Project-Oxcart/Project-Oxcart/actions/runs/44023365449):
  **passed**. The retained machine-readable summary (`evidence/fsi-native-review.json` in OXCART)
  records the exact tested commit, runtime versions, equilibrium metrics and
  failure outcomes. The iteration-limit case reached three native solves and
  was rejected by the independent equilibrium check despite preCICE stopping.

Repeat the component check on Windows using the reviewed shared process owner:

```powershell
python structures/anvil/scripts/validate_fsi_mesh_motion.py --output C:\runs\fsi-mesh-check --su2-def C:\SU2\SU2_DEF.exe
```

## Repeatable native acceptance

Run the included full acceptance in the qualified Linux environment:

```bash
python structures/anvil/scripts/validate_two_way_coupling.py \
  --output /work/fsi-acceptance \
  --su2-cfd /opt/su2/bin/SU2_CFD \
  --su2-def /opt/su2/bin/SU2_DEF \
  --calculix /opt/calculix/ccx
```

It runs a native baseline, Gmsh solid mesh, clamped-patch pair and independent
final checks. Acceptance also requires nonzero displacement, a measurable change
in CFD pressure, rollbacks in both participants, and accepted implicit convergence.
It writes `acceptance.json` and retains every native artifact. This small coarse
mesh is an integration test; pressure/stress mesh convergence requires separate
larger cases. It also executes four negative cases through the native participant
entry points: cancel after the first native CFD evaluation, a startup wall-time
deadline, a displacement-cap rejection after native CalculiX, and exhausted
implicit iterations. Each must fail or cancel and must reject successful archive
reopening. No fixture substitutes for any solver in this acceptance script.

The `ANVIL native FSI acceptance` GitHub Actions workflow installs the pinned
preCICE/CalculiX environment and the checksum-verified official SU2 release. It
uses CPU TCP/shared-memory UCX transports for the single-host pair and retains
the complete native evidence plus the conda environment inventory as artifacts,
including failed runs. Run that workflow alongside the lightweight contracts
when changing coupling, canonical preparation, pressure extraction or mesh motion.

Official API references:

- [preCICE mapping](https://precice.org/configuration-mapping.html)
- [preCICE implicit coupling and checkpoints](https://precice.org/couple-your-code-implicit-coupling.html)
- [SU2 configuration reference, SURFACE_FILE and DV_FILENAME](https://github.com/su2code/SU2/blob/master/config_template.cfg)

Merge the one-way PR first, then retarget this stacked PR to `main`.
