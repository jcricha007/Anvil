# ANVIL 036C: checked time-resolution evidence reports

Stacks on 036B without changing study calculations or acceptance tolerances.

## Export

`python -m anvil export-forced-time-report PATH_TO_STUDY --output evidence.md`

The desktop **Export checked Markdown report** control is available only for a
loaded time-resolution study. Editing the request or clearing the review disables
it. It passes the reviewed report snapshot back to the reader, so stale evidence
cannot silently be exported. Canceling the save dialog writes nothing.

Both entry points call `read_forced_time_study` before creating output. The Python
exporter accepts an optional `expected_report` snapshot. Invalid inventories,
changed child evidence, altered derived results and mismatching snapshots are
rejected. Choose a new `.md` file outside the immutable source study. Existing
files are never overwritten. The deterministic report contains study and child
request digests, child archive identities, solver executable digest, all three
sample intervals and sampled peaks, absolute/relative tolerances, both pair
comparisons, and explicit final-pair PASS/FAIL. An unmet criterion is valid
reviewable evidence, not an export error.

Desktop row zero describes the baseline. Selecting 2x shows the 1x-to-2x diagnostic
pair; selecting 4x shows the 2x-to-4x acceptance pair. Each of four checks lists
its error, allowed error, scale, units and outcome instead of raw JSON.

## Meaning and limits

Only the final pair determines acceptance. Each error must be no greater than
absolute tolerance plus relative tolerance times scale. The report distinguishes
coincident component checks from sampled peak checks. It establishes neither
mesh/modal convergence, physical validation, nor a bound on between-sample peaks.
Archive integrity is not proof of authorship. Export replays evidence and does not
execute a new native solve.

## Verification

Focused synthetic tests exercise deterministic bytes, exact request/solver
identities, passing and failing final pairs, unsafe outputs, stale reports,
checksum changes, altered results, mixed solver identity, CLI routing and Qt
control behavior. Synthetic fixtures are not native solver validation. Existing
native acceptance gates remain separate and must be included in the eventual
stack-wide qualification before merging.

### Local qualification (2026-11-07)

- Related forced-response pytest set: 95 passed, 4 skipped (Qt opt-in tests).
- Explicit offscreen Qt time-study and existing forced-response acceptance scripts passed.
  The initial existing-script invocation used a relative directory and hit its
  absolute-path assertion; the corrected absolute-path invocation passed.
- Time-study screenshot was inspected with a test-process-only Arial font loaded
  from Windows Fonts; no application or system font setting was changed.
- Replay-only export from the fresh 036B native pulse archive passed. Study digest
  `ade62086f5c34a9403e260e3e3b67d05de0f4038cc32fd6da01e0deb03bea528`, solver digest
  `e18360eb32a5cd48f91a212c57069212cd8e27d2f798a599a78106bd0b3ecc1f`.
  Report inspection confirmed 60/120/240 samples at 0.0004/0.0002/0.0001 s, final
  pair PASS, finest sampled displacement 5.1966866458391428e-05 m and IP von Mises
  1433914.2760322632 Pa, plus all numerical limitations. No new native solve ran.
