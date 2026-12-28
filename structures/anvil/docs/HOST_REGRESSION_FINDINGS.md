# Broader Windows host regression findings

The December 9, 2026 integration sweep selected nine new ANVIL modules and all
185 SKYFALL modules in the ANVIL runtime. All 194 selected modules were attempted
across hash-matched, disjoint isolated runs. The original report remains failed:
27 modules failed, with 2,070 passed, 60 skipped, 108 failed and six errored
counted test records. One module's inconsistent JUnit report was refused and is
not included in those counts. Evidence:
`C:/workspace/anvil-final-integration-complete-inventory.json`.

This broad probe includes tests for other applications whose full runtime
dependencies were not installed in ANVIL. It supplements the feature-specific
native and integration checks; it is not a clean complete SKYFALL qualification.
The following corrections retain the original failed evidence.

| Finding | Correction or remaining boundary |
|---|---|
| Windows refused durable journal hard links before bound save/export | PR #1042 uses exclusive Windows rename, retaining POSIX hard links, no-overwrite semantics and ownership checks. Journal/recovery/export tests and real Tk save/recovery/close passed. |
| A 100,000-character test parameter became a Windows environment variable | A concise explicit test identifier preserves the complete oversized payload and refusal assertion. All 18 CAD diagnostic tests passed. |
| Old HELIX binding/export fixtures requested twin-engine geometry disallowed by current physical intake checks | Use a supported nonbaseline configuration for binding and a selected 1% wing-area increase for export. Admission checks and snapshot/provenance assertions remain unchanged. Actual surface/solid export and malformed-result cleanup passed. |
| The ANVIL child-process harness expected a generic close prompt removed in #990 | It now forbids that prompt and additionally checks dirty-editor visibility and retained edits before intentional closure. All 39 reference tests passed, including the actual spawned child. |
| Repeated Tk roots intermittently failed during interpreter setup | The runner preserves every collected case in separate processes for known ANVIL Tk modules and explicitly selected host modules. All 27 exit-action, Coreweave and native-home cases passed without skips, with exact case inventories and unchanged source hashes. |
| A bound-editor acceptance waited on a removed HELIX panel | It now uses the current adapter/session busy contract; actual save, pending recovery, retry and close assertions passed. |
| Other host tests depend on installed WHISPER distribution metadata, Typer or runtime capacity | Recheck in the relevant declared application runtime before classifying them as production regressions. Source-path availability does not supply distribution metadata. |
| Other failures cover GUI layout, changed WHISPER wording, mesh test fixtures and HELIX-to-WHISPER rounding | These remain separate host/WHISPER test maintenance; ANVIL's native pressure handoff checks passed independently. |
| PROMETHEUS process test received Windows job quota error 1816 | The failure reproduced serially and remains unresolved in this environment. |

Do not add overlapping focused counts to the original aggregate or rewrite its
failed status after individual repairs. The [current capability index](CURRENT_CAPABILITIES.md)
and [runtime evidence](RUNTIME_PORTABILITY.md) distinguish delivered analysis
behavior, completed acceptance, optional skips and remaining engineering scope.

Follow-up evidence: `C:/workspace/anvil-host-check-fixes.xml` (102 passed,
three privilege skips), `C:/workspace/anvil-tk-host-final` (27 passed, no skips),
`C:/workspace/anvil-owned-export-geometry-fixture.xml` (three native export tests
passed), and `C:/workspace/anvil-portable-host-fixed.xml` (all four portable
workspace tests passed after the journal fix).
