# Review preCICE mesh and coupling-tolerance sensitivity separately

This offline review gate is for the existing generic planar clamped-patch
benchmark. It does not launch a participant or qualify fluid–structure
interaction. First generate and retain each solver archive with the native workflow. See [quasi-static coupling](WHISPER_TWO_WAY_COUPLING.md).

Prepare a reviewer-authored JSON plan and a folder of retained summaries, then
run from a Python environment with ANVIL installed:

```text
python -m anvil.precice_refinement PLAN.json SUMMARY_DIRECTORY
```

The folder contains `conditions.json`, `monitor-definition.json`, copies of
the original `run.json` files named `level-01.json` through `level-0N.json`,
and a copy of the tighter-tolerance rerun named `tighter-tolerance.json`.
Files must be static, regular and at most 256 KiB each.

For independent replay, add `--archive-directory FULL_ARCHIVES`. Put the
complete retained preCICE archives in `level-01/` through `level-0N/` and
`tighter-tolerance/` beneath that directory. Each archive's `run.json` must
exactly match its summary copy. The reviewer replays the accepted solver
evidence and checks both mesh digests, both cell counts, and actual archived
coupling tolerances against the plan. The native executable digests, the CFD
solver recipe and all non-tolerance coupling settings must also be identical
throughout the mesh series and the tighter-tolerance rerun. In this mode use the raw CFD mesh
SHA-256 and ANVIL's canonical `case_digest` of the structural mesh. Physical
mesh sizes, monitor values, and conditions remain reviewer declarations.


## Plan fields

- `format`: `anvil-precice-refinement-review`; `schema_version`: `1.0`.
- `minimum_h_ratio`: a declared coarse-to-fine minimum, greater than 1 and
  at most 10. Choose consistently defined physical mesh sizes for the fluid
  and solid; do not infer a length from count alone.
- `mesh_drift_limits` and `tolerance_drift_limits`: separate positive absolute
  budgets, each with `displacement_m`, `force_n` and `moment_nm`.
- `levels`: 3–6 entries in explicit coarse-to-fine order. Each entry includes:
  - `conditions_sha256`, `monitor_definition_sha256` and
    `run_summary_sha256`: raw lowercase SHA-256 of the corresponding retained
    file. The first two must remain constant. The conditions declaration should
    record geometry/domain, materials, restraints, pressure reference, solver
    identities and non-refinement settings. The monitor declaration should
    document mesh-size definitions, sampling support, reference point and
    coordinate frame.
  - `resolution`: `fluid_h_m`, `solid_h_m`, `fluid_cells`, `solid_cells`,
    `fluid_mesh_sha256` and `solid_mesh_sha256`. Both mesh identities and
    counts must change, and both mesh sizes must decrease by the specified
    minimum on every step.
  - `coupling_tolerance`: `relative`, `absolute_displacement_m` and
    `absolute_force_n`, unchanged across the spatial series.
  - `monitors`: `maximum_displacement_m`, `net_force_n` (three-component
    vector) and `net_moment_nm` (three-component vector). Use comparable
    physical values and reference points, not a nodal sum of displacements
    or an unnormalized nodal displacement norm, which changes with count.
- `tighter_tolerance`: one entry of the same shape, with identical finest
  resolution and mesh identities, three smaller coupling tolerances, and a
  distinct retained summary.

## Decision boundary

The gate checks the summary hashes, experimental run status and recorded
equilibrium bounds. The last **two** consecutive mesh differences and the
finest-grid tolerance difference are checked separately. Vector differences
use Euclidean distance, so changes in direction are visible. Earlier mesh
steps remain visible even though they do not decide the fine-grid gate.

Exit 0 means within the declared budgets; exit 1 means a budget was exceeded;
exit 2 means the input or receipts were invalid. The reviewed engineering
values, mesh hashes, tolerance declarations and physics descriptors are
reviewer-provided in summary-only mode. Archive mode checks identities,
cell counts, tolerances and the fixed controls above but does not derive physical mesh sizes, monitor
values or validate the declared conditions. This check
establishes neither an order of accuracy nor a grid convergence index.
Run independently replayable benchmarks and compare with an independent
physical or analytical reference before claiming any qualification.
