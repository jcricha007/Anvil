# ANVIL 010 — selected-solver mesh studies

Version 0.10.0 extends native MYSTRAN selection to generated-plate and imported-
project refinement studies. The study runners already accepted injected backends;
this increment exposes selection through request JSON, CLI and desktop, and makes
solver provenance part of the archived study contract. It adds no external repo,
solver formulation, native binary, new input tab or coupling dependency.

ANVIL 009 passed the five real Windows backend tests and user-confirmed desktop
solve/export/reopen acceptance before this work. Native study acceptance is
separate and must run on the selected platform.

## Selection and contracts

Study requests and reports now use **schema 1.1**. Requests include `backend`,
defaulting to `solidspy`; ordinary CLI values are `solidspy` and `mystran`.
A legacy 1.0 request without a solver field normalizes to 1.1 with SolidsPy.
A 1.0 document claiming a different backend is rejected; change its schema to
1.1 or use the explicit CLI override. Existing legacy example request files
remain present to exercise migration. Core case/result, mesh/project, refinement
and single-run manifest contracts remain 1.0. New 1.1 study reports are not
intended to be read by old strict 1.0 study models. Full-study restore is not
added; individual exported level runs remain reopenable with Open run.

CLI precedence is explicit `--backend`, then the saved request's backend, then
the legacy/default SolidsPy choice. Overrides are recorded in the effective
archived request and do not edit the source file. Native `--executable` and
per-level `--timeout` are runtime options; portable JSON never stores executable
paths or arbitrary launch arguments. Opening a document or reading an archive
never launches a solver.

```python
from anvil import StudyRequest, run_mesh_study
from anvil.backends.mystran import MystranBackend

request = StudyRequest(backend="mystran")
run = run_mesh_study(request)  # ANVIL_MYSTRAN_EXECUTABLE, default diagnostics ./runs

# A larger host owns executable and artifact locations without a GUI.
run = run_mesh_study(request, backend=MystranBackend(
    executable="/absolute/path/to/mystran", timeout_s=120,
    diagnostics_root="native-diagnostics",
))
```

A named `backend=` argument overrides the request and records that effective
choice. An injected adapter must return the backend named by the request. Hosts
may use their own nonempty label when injecting an adapter. Every result must
match the selected backend and the first completed result's version; a mismatch
stops the study before appending that level. No mixed-solver or mixed-version
response history is accepted. Native execution retains the per-run executable
hash and version checks from 009, including propagated printed-output precision.
No SolidsPy import/reference solve occurs in a native study.

## Records and failure retention

Each completed row includes `backend` and `backend_version`. The full study
JSON/CSV, level index and top manifest record provenance; every level remains a
normal case/result archive with its own provenance/checksums. Export revalidates
the recipe, physical assignments, level summaries and backend/version associations
before creating an output directory. Refinement maps describe only completed
project levels; no failed candidate is presented as a solved mesh.

A solve error stops with `stop_reason: solver_failed`, a nonempty `failure` and
`failed_level`, the one-based index immediately after the completed levels.
Completed cases/results/projects and lineage remain exportable, even if zero
levels finished. The failure message preserves a native diagnostic path when a
native process produced one. Missing optional solvers likewise become a failed
study without a fallback. An invalid request or unknown named backend fails
preflight instead. Non-solver programming errors still propagate.

The CLI exports the partial study and prints its directory, failure and completed
count, then returns exit code **2**. A normal tolerance/level/mesh limit or boundary
cancellation returns 0 with its explicit stop reason. `level_limit` is not a
convergence claim. Desktop failure shows the message and retains Load finest
completed result / Export full study when applicable. Stop after current solve
still acts at solve boundaries; the in-flight native process remains bounded by
its configured timeout and output limits.

The study captures the selection when launched. The desktop button and running
status name the selected solver. Completed plot titles, captions and results use
the stored provenance even if the next-solve dropdown later changes. Existing
stale-job revision protection, physical region preservation, mesh budgets and
successive-mesh stopping rules are unchanged. Response tolerance never certifies
stress convergence or bounds solution error.

Raw native diagnostic folders remain separate from the portable study archive.
Each native level result records its diagnostic path; moving the portable archive
does not move those diagnostic folders. Retain them when investigating failures.

## Validation

Tests exercise both study types with analytical tension output and a mocked
native process while forbidding SolidsPy imports/reference calls. They cover
saved solver choice and CLI override, per-level provenance/archive reopening,
failure at levels 1/2/3, cancellation, mixed solver/version rejection, legacy
request migration and archive tampering before output creation. Two additional
Tk workflows exercise selected native studies and partial-failure export.

Local full-suite validation: **304 passed, 29 skipped**; `compileall` passed.
Skips comprise 14 Tk workflows and 15 native tests, including the three new
native study tests. No native executable or display is available in this Linux
environment.

Three optional actual-MYSTRAN tests cover tension, the four-level cantilever
ending at 18,432 triangles, and a four-level L-bracket ending at 13,824 triangles.
They forbid SolidsPy imports/reference calls, verify stop reasons and provenance,
check the exact tension displacement, and reopen archived levels. Native or Tk
skips in Linux do not establish Windows acceptance.

## Windows PowerShell acceptance

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-010-native-studies
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-010-native-studies
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain native diagnostics." }

& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_study_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native study acceptance failed; retain diagnostic folders." }

& .\.venv\Scripts\python.exe -m anvil converge .\examples\cantilever-mystran-study.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native plate study failed; retain its partial archive." }

& .\.venv\Scripts\python.exe -m anvil converge-project .\examples\l-bracket-project-study.json --backend mystran --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native project study failed; retain its partial archive." }

& .\.venv\Scripts\python.exe -m anvil
```

Require **3 passed**, no skips, in the targeted native study suite. The native
cantilever should finish four levels with `tolerance_met`; the L-bracket should
finish four with `level_limit` for its 1% energy criterion. Neither result certifies
corner/clamp peak stress. Both CLI outputs must identify `backend: mystran`.

In the desktop select `mystran`, then Run mesh study with the default cantilever.
Confirm native provenance in the history title, Load finest completed result and
inspect displacement/stress, then Export full study. Change the next Solver to
`solidspy`: the completed history/result must remain labeled mystran. An ordinary
single-result Export run/Open run remains available for the finest result.
