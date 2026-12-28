# Windows export and test isolation

Updated December 9, 2026.

## Completed-file export publication

Harmonic VTU fields and PVD cycles now use a shared exclusive publication helper.
On Windows, a same-filesystem rename publishes the completed stage and refuses
an existing target. On POSIX, exclusive hard-link creation retains the original
no-clobber behavior. There is no overwrite or partial-copy fallback.

This resolves the managed Windows folder failure at `os.link` without weakening
the concurrent-writer guard. PVD is still published only after every sibling
VTU frame is complete. Source archives remain unchanged, and failed publication
cleans only the export's own staging files.

The platform distinction follows the [Python os.rename contract](https://docs.python.org/3/library/os.html#os.rename):
Windows refuses an existing destination; Unix file rename may replace it.

## Reproducible regression isolation

From the repository root, use the intended ANVIL Python:

```powershell
python structures/anvil/scripts/Test-IsolatedRegression.py `
  --output C:\workspace\anvil-isolated-check `
  --module-timeout 900 --timeout 14400
```

The output directory must be new. Add `--include-skyfall` to include the complete
SKYFALL test-module inventory. Repeat `--test-file path/to/test_module.py` for a
focused check; focused selections are labelled explicitly in the report.
Add `--isolate-test-file path/to/test_module.py` to run every collected case in
a selected lifecycle module in a separate interpreter. This option also works
with SKYFALL modules; it cannot silently add a module outside the selection.

The runner:

- Starts each test module in a fresh interpreter, separating Qt/Tk state.
  The legacy Tk workflow and solid GUI modules are collected once and then each
  test case runs in its own interpreter. This prevents intermittent native Tcl failures when
  repeatedly destroying and recreating application roots within one module.
  Every collected case ID and child result remains in the report.
- On Windows, initializes installed Gmsh/PyCCX before pytest can import GUI DLLs.
  An installed but broken library fails the child; it is not silently skipped.
- Supplies ANVIL, WHISPER, SKYFALL and owned-process source paths from the same
  checkout. Removes inherited pytest selection flags and leaked current-test IDs.
- Uses a unique module temporary directory within the new evidence folder,
  avoiding deeply nested sandbox temp defaults. Choose a short output path as
  shown above; native work-root path-length checks are unchanged.
- Retains a separate log, JUnit result and exit status for every module, plus
  source hashes and an aggregate summary. Missing/crashed/empty/failed modules
  cannot produce a successful summary. Timeouts stop the campaign.
- Preserves optional-native test flags and skip reasons. A green host check does
  not qualify solvers whose opt-in checks were skipped.

ANVIL tests also collect retired GUI reference cycles on the main thread between
tests. This prevents a subsequent numerical worker from becoming the thread
that finalizes an earlier destroyed Tk interpreter. Production GC behavior is
unchanged.

The existing monolithic `Test-HostRegression.py` remains available for comparison.
An isolated pass must not be presented as proof that arbitrary mixed Tk/Qt
tests can share one interpreter. External solver qualification remains separate.

## Validation

On the Windows validation PC, native filesystem publication checks passed 3
tests and harmonic field/cycle replay/export passed 30 tests. These include
VTK's PVD time-series reader, frame data roundtrip, racing-writer preservation,
source-tamper refusal and staging cleanup after resource-budget failures.

Host-report and isolation-runner unit tests passed 26 checks; the final runner
selection passed 10 again after timeout campaigns were made fail-stop.

A real isolated sequence of ANVIL Tk workflow, Qt aircraft-preset restore and
SKYFALL reactive-widget modules passed **31 tests, 2 skipped**. The skips are
the explicitly opt-in Kratos desktop lifecycle. This is a focused acceptance
set, not a full-suite certification. Evidence is retained under
`C:/workspace/anvil-isolated-desktop-validation` and
`C:/workspace/anvil-portable-exports2.xml`.

The broader module campaign subsequently reproduced native Tcl exception
`0xc0000008` while the legacy workflow module created its third application
root. Per-case isolation now preserves all 28 collected cases in independent
processes. The final focused run passed **37 tests, 2 skipped** (26 Tk workflow
cases plus 11 runner checks; two Kratos opt-ins skipped). Its evidence is in
`C:/workspace/anvil-isolated-tk-cases`. The earlier failed campaign remains
retained and is not counted as a full-suite pass.

The dedicated runtime-portability workflow repeats export and reporting
regressions on Windows and Linux.

The complete 187-module ANVIL inventory on runtime source `e010b99f` was then
covered by the 73 completed v4 modules and three disjoint 38-module partitions.
Source inventories remained identical; the aggregate contained 1,998 passed,
151 skipped, zero failures and zero errors. This is combined isolated coverage,
not a single pytest process or a complete run of the later feature branch.
Evidence: `C:/workspace/anvil-runtime-complete-inventory.json`. Native opt-ins,
platform privileges and one Tk setup skip remain explicit in that report;
skipped checks do not become qualified by aggregation.

The combined feature branch separately passed its nine new ANVIL modules and
119 reactive/flight/handoff tests. Broader SKYFALL coverage exposed earlier
Windows save-journal, Tk lifecycle and fixture issues; those failures are
retained and do not count as a passing SKYFALL suite. Both Windows and Linux
runtime-portability GitHub jobs passed on PR #1040.

One of those skips was the second solid GUI test failing to initialize Tk in
a reused interpreter. That exact case passed alone; the final runner now
isolates both solid GUI cases by default. A separate focused check of the
expanded runner, both solid GUI cases, and all five SKYFALL Coreweave lifecycle
cases passed **21 tests with no skips**. The Coreweave cases use the explicit
`--isolate-test-file` option. Every original collected ID is retained in
`C:/workspace/anvil-tk-isolation-expanded/regression-summary.json`. The older
aggregate and its unexpected Tk skip remain recorded; these follow-up checks
do not rewrite it or claim skipped solver qualification.

On the combined feature branch, explicit per-case runs of SKYFALL exit actions,
Coreweave native integration and native home passed all 27 cases without skips.
Every collected ID ran exactly once and both source inventories stayed unchanged;
see `C:/workspace/anvil-tk-host-final`. The original broader host failure report
remains retained in [host regression findings](HOST_REGRESSION_FINDINGS.md).
