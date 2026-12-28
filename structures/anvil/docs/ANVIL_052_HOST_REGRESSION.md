# ANVIL 052: repeatable complete host regression

The latest native integrations have separate acceptance evidence, but their
minimal solver environments are deliberately not full ANVIL test environments.
The new `scripts/Test-HostRegression.py` runs the entire host suite with a
chosen host interpreter, without modifying any existing solver installation.
It records source-file SHA-256 hashes before execution and verifies them after,
Python and core test dependency versions, exact invocation, exit status, elapsed
time, JUnit counts and individual skip reasons. Git identity and working-tree
state are recorded when available. Dirty sources are disclosed and hash-bound,
not silently labeled as a pristine commit.

A pass requires exit zero, valid JUnit with at least one passing test, no failures
or errors, and unchanged source. Missing packages, missing/malformed output,
inconsistent JUnit counts, all-skipped or empty runs, timeout, test failures and source changes cannot pass.
An existing evidence directory is never overwritten. The full pytest log and
JUnit XML accompany the summary, including on failed runs when available.

## Run

Use a dedicated host environment with the existing package extras:

```powershell
py -3.12 -m venv .venv-regression
.\.venv-regression\Scripts\python.exe -m pip install -e '.[test,solidspy,gui,thermal]'
.\.venv-regression\Scripts\python.exe scripts/Test-HostRegression.py --output runs/host-regression-052
```

Alternatively select an already provisioned host interpreter. No install is
performed by the runner. Additional optional dependencies and opt-in tests
remain separate. The runner forces source imports to this checkout and removes
inherited `PYTEST_ADDOPTS` so hidden selection flags cannot reduce the suite.
It forces noninteractive Matplotlib and offscreen Qt. This is not visual desktop
acceptance. Timeout defaults to one hour and can be set from 1 to 14,400 seconds.
The timeout bounds the pytest process, not a general operating-system process
sandbox; external solver workers retain their existing timeout controls.

For the qualified native Kratos tests, retain a separate pinned solver runtime:

```powershell
$env:ANVIL_KRATOS_TEST='1'
$env:ANVIL_KRATOS_PYTHON='C:\Users\YourName\anvil-runtimes\kratos-10.4.4\Scripts\python.exe'
python scripts/Test-HostRegression.py --output runs/host-regression-with-kratos
```

No other runtime is activated implicitly. Native and desktop opt-in flags are
recorded. The report does not claim general native qualification, GUI validation,
mesh convergence, continuum accuracy, or CFD/FSI qualification. Skips must be
reviewed, not counted as successes. Hashes bind retained evidence to source;
they are not authenticity protection against a deliberately forged report.

## Verification

16 focused tests cover successful evidence, retained skip reasons, source
changes, nonzero exit, missing/malformed/empty/all-skipped JUnit, test and
collection errors, timeout, missing dependency, no overwrite and cache exclusion.
The first complete diagnostic run reached 1,610 passed / 128 skipped with one
failure: the CLI inventory test retained a 27-entry expectation before FEniCSx and
Kratos added two bounded entries. The corrected test expects 29 unique entries
and explicitly verifies the new integrations remain partial and runtime-unprobed.
The combined runner/CLI focused suite passed 23 tests.

Final complete Windows run on code commit
`4d287227bf8f7929e49bb0bb72b822799bb7a997`: **1,611 passed, 128 skipped,
zero failures/errors**, 1,739 total, exit 0, 821.172 seconds including preflight.
Source inventory remained unchanged and the ANVIL working tree was clean.
All 18 Kratos test cases executed without skips or failures using the isolated
10.4.4 runtime. Other native and desktop opt-ins were not enabled. Remaining
skips include explicit native/desktop gates and unavailable Windows symlink
privileges. This is a full host-suite pass, not all-native qualification.

Machine-readable evidence (`ANVIL_052_WINDOWS_RESULTS.json` in OXCART) records counts,
skip reasons, source commit, interpreter/core dependency versions, source
inventory digest and hashes of retained local log/JUnit/full-summary artifacts.
An independent read-only review found no remaining blocking issue after optional
Git handling and declared JUnit count checks were added. No paid CI or merge
was performed. Documentation/evidence commits after the tested commit do not
change the source inventory.
