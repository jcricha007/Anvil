# Native mode-count x time-resolution sensitivity

ANVIL 038 adds a bounded 3 x 3 native study. The strict request declares three increasing retained-mode counts (default 6, 12, 20), refinement factors exactly [1, 2, 4], and explicit displacement/stress absolute and relative tolerances. Mesh, material, density, damping, force pattern and physical piecewise-linear force history remain fixed. Time refinement interpolates each original interval without moving knots. The reference request uses the lowest declared mode count.

All nine requests validate before creating a study directory or starting a solver. Existing limits include 20 retained modes, 300 output frames, 60,000 element-frames per child, and time limits; the study additionally bounds aggregate element-frames to 315,000. Artifact budgets are enforced throughout execution and replay. Cancellation/failure preserves evidence but cannot be inspected/exported as a completed study.

## Comparison

All twelve neighboring edges are retained. Passing requires all FOUR edges bounding the final 2 x 2 corner: both final mode counts at refinements 2 and 4. Each edge compares every nodal displacement component and integration-point stress component at coincident timestamps, plus independently sampled maximum displacement norms and von Mises stress. Error must be no greater than absolute tolerance + relative tolerance times the larger field/peak scale. Zero histories therefore have meaningful absolute limits. Earlier edges remain diagnostic even if they fail.

This establishes only **local joint sensitivity** under the declared tolerances. It is not mesh convergence, physical validation, global modal convergence, or a guarantee of continuous-time peaks. A pulse may legitimately fail sensitivity while all native solves and evidence checks succeed. Never loosen tolerances to hide this result.

## Commands

From `structures/anvil`, with the package installed or `PYTHONPATH=src`:

```
python -m anvil schema forced-joint-study
python -m anvil run-forced-joint-study examples/forced-joint-study.json --executable PATH_TO_CCX --output runs
python -m anvil inspect-forced-joint-study STUDY_DIRECTORY
python -m anvil export-forced-joint-csv STUDY_DIRECTORY --output NEW_FILE.csv
python -m anvil export-forced-joint-report STUDY_DIRECTORY --output NEW_REPORT.md
```

Run returns 0 for criteria_met, 1 for criteria_not_met. Inspect returns 0 for either valid completed outcome and includes the complete checked nine-row summary and twelve comparison records. CSV exports nine summary rows, child request digests, solver identity, study digest and scope, plus incoming time/mode comparison errors, allowances and pass flags. Blank edge cells mean no preceding neighbor, not a passing test. CSV destinations must be new and outside the source study. Snapshot-bound API export rejects a changed report.

Replay checks the complete file inventory/digests, ordered unique nine-child set, every regenerated child request, executable identity, child native evidence and all field/time alignments, then recomputes every reported result and status. Hashes bind evidence consistency, not third-party authenticity.

## Combined native qualification

```
python -m anvil acceptance-forced-joint --require-native --executable PATH_TO_CCX --output runs/qualification-joint
```

This one command performs eighteen fresh native runs: a full pulse grid and a zero-history grid. It replays and exports both, requires the zero grid to pass and all zero sampled peaks to be exactly zero, and retains complete native child evidence. Qualification success means native execution/replay/export and zero acceptance passed; pulse sensitivity is explicitly reported as measured `criteria_met`, which may be false. Without `--require-native`, absent native tooling is reported as unavailable rather than counted as native success.

Synthetic tests separately cover budget preflight, physical force invariance, all four corner cells, aliasing, component sign changes, mixed-mode sensitivity, partial failures/cancellation, timestamps, fields, inventory, request/solver/digest/status/report tampering and snapshot exports. No Qt workflow is introduced in this increment.

See [checked joint evidence reports](ANVIL_039.md) for readable child identities, all twelve edge checks, and the four-edge acceptance boundary.
