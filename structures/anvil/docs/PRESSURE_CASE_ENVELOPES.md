# Compare WHISPER pressure load cases

Use **Exchange > Compare CFD pressure cases** in standalone ANVIL or its SKYFALL
workspace. The same action is searchable through **Workflows** (Ctrl+K).

1. Complete pressure studies with **CFD pressure load case / results**.
2. Add two to sixteen retained `one-way-*` run folders and give each a unique label.
3. Select **Compare cases**. Every source replays its retained CFD, pressure
   transfer and native structural checks in a background task.
4. Choose a maximum field or its governing-case field. Case IDs map to the
   displayed source list. Geometry remains undeformed because an envelope does
   not represent a single equilibrium state.
5. Select **Export envelope**. ANVIL replays all cases again and rejects changes
   to any reviewed source identity before writing the report.

Comparison requires identical node order, coordinates, C3D10 connectivity and
isotropic elastic constants. Material names and surface aliases may differ.
Different supports are permitted and explicitly recorded; compare the listed
restraint counts and hashes when interpreting a load campaign. This workflow
does not modify the active structural case, promote results into SKYFALL's
current-job graph, start a CFD/FEA solve or combine load vectors.

## Fields and source evidence

| Field | Envelope rule |
|---|---|
| Displacement | Maximum vector magnitude at each node |
| Nodal von Mises | Maximum extrapolated/averaged nodal stress |
| Integration-point von Mises | Maximum over the four unaveraged Gauss points of each element, then over cases |
| Governing case | One-based source index for each corresponding maximum; exact ties retain the first case |

Sources are replayed sequentially. Only one source's full result and the scalar
envelopes are needed in memory. Existing CFD/FEA evidence and solver gates remain
authoritative; a successful comparison is not aircraft strength qualification.

Each new `pressure-envelope-*` report folder contains:

- `nodes.csv`: one-based node IDs, SI coordinates, displacement/nodal-stress
  maxima and their governing case IDs.
- `elements.csv`: one-based element IDs, peak integration-point stress and its
  governing case ID.
- `envelope.json`: completion manifest, CSV hashes, mesh identity and per-case
  source ledger. The ledger records the retained CFD run/execution identity,
  pressure hash, opposing pressure, unloaded/mapped structural input hashes,
  native-evidence pin, material, supports, transfer audit and acceptance checks.

Reports are derived artifacts, not portable solver archives. Retain the listed
CFD/FEA source folders for independent replay. A canceled write may leave partial
CSV files; it has no completion manifest. Closing during work requests
cancellation and waits for the worker to acknowledge it. Late completions do not
repopulate a canceled comparison.

## Validation, December 8, 2026

The expanded Windows coupling/host selection passed **173 tests, 4 skipped**,
followed by 24 envelope tests after adding atomic report completion. The skips
are POSIX process-ownership checks. The envelope tests
cover independent governing cases, first-case ties, mesh/material mismatch,
invalid selections/results, source changes before export, cancellation, CSV
values/hashes, and the real Qt lifecycle with all six rendered fields.

A native SU2 uniform-flow pressure patch supplied 1 and 2 kPa gauge load cases
on the same 322-node / 137-element structural mesh. The second case ran fresh
CalculiX 2.23; both archives were independently replayed for comparison/export.

| Maximum-field ratio, 2 kPa / 1 kPa | Measured |
|---|---:|
| Displacement magnitude | 1.99999910 |
| Nodal von Mises | 2.00000896 |
| Integration-point von Mises | 2.00000093 |

The higher load governs the integration-point stress in every element. A real
Qt comparison opened those native archives, displayed all six fields and left
the active case unchanged. Evidence on the validation PC is in
`C:/workspace/anvil-pressure-envelope-native`.

This is the first same-mesh pressure-case envelope increment. Batch flight-case
authoring, reusable campaign manifests, portable project packaging, stress
allowables, automatic reruns and cross-mesh envelopes remain future work. The
[linked handoff](SKYFALL_WHISPER_HANDOFF.md) still captures the exact current
WHISPER job for individual studies. This comparison uses immutable archived
CFD identities; it does not guess historical SKYFALL job IDs from current state.
