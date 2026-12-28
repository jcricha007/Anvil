# ANVIL 014 — verified saved beam review

Version 0.14.0 adds a dedicated solver-free reader for passing straight-cantilever
beam checks produced by 013 or later. PR149 / 013 is merged as reported by the
user. The existing experimental native beam model and membrane case/result
contracts are unchanged. No third-party repository or runtime dependency is added.

## Desktop and CLI

In **Beam benchmark**, **Open beam run** selects a passing `beam-export-*` check
folder or a portable `beam-run-*` folder. Existing 013 folders require no migration.
A fresh passing native check automatically opens in the same review view.

- Summary: original application/solver version, beam name, native tip values,
  external work, comparison checks and source directory.
- Native nodal values: zero-based node IDs, global coordinates, native ux/uy/rz,
  and native SPC Fx/Fy/Mz. Scroll horizontally for all columns.
- Beam view: undeformed axis, deformed native grid polyline and reference grid
  polyline, with explicit scale and pan/zoom controls. Straight segments join grids;
  no Hermite shape interpolation, continuum displacement field or stress is implied.
- Save portable run: creates a new verified folder retaining all listed native
  audit files and the original report/provenance.
- Export node CSV: all six native displacement/rotation components and all six
  native SPC force/moment components, in SI. CSV must be outside the source run.

Changing model inputs clears the loaded review/table/plot and disables review
exports. Invalid saved files are verified before replacing the displayed run.
Opening, copying, plotting and CSV export never locate or run a solver and never
use the old absolute executable path. The main workbench case/result is retained.
Main **Open run** / `inspect-run` remain for membrane archives; beam review has a
separate, explicit API and CLI.

Commands:

```text
anvil inspect-beam-run RUN_OR_BEAM_CHECK_JSON
anvil copy-beam-run RUN --output SHARED_RUNS
anvil export-beam-csv RUN --output beam-nodes.csv [--overwrite]
```

Public API: `BeamNodalResult`, `LoadedBeamRun`, `read_beam_run`,
`export_beam_run`, `export_beam_csv`. Optional Matplotlib view:
`beam_plotting.draw_beam_run`.

## Verification boundary

The reader requires a completed, passing MYSTRAN 19.0.0 nodal beam check, strict
recipe identity, expected model scope and original 1e-5 tolerance. Failed checks,
export-only folders and unsupported report versions cannot be promoted to review.
It verifies every listed file checksum and rejects missing, linked or unsafe
payload paths. Report size is limited to 128 KiB, inventory to 256 files, each
payload to 64 MiB and the total payload budget to 512 MiB. JSON duplicate keys and
nonfinite constants are rejected. It never follows the recorded executable path.

The source/export manifest must match the beam/reference/deck hashes; source and
executed decks must match. Native JSON must exactly match the saved F06 six-DOF
nodal tables. The reader parses the already verified F06 bytes using the shared
nodal parser. It independently reproduces reference fields, the passing nodal
comparisons, equilibrium and external work. Small energy checks preserve relative
accuracy; a tiny positive work value cannot be replaced by zero under a broad
absolute tolerance. Historical source application versions remain intact.

Portable publication stages bounded payload copies, verifies the staged run,
and renames it into a unique `beam-run-*` folder. Failed publication cleans only
its owned staging directory. Source runs are retained. A copy still opens after
the original folder and solver configuration are removed. Checksums provide
integrity and internal consistency, not cryptographic proof of authorship or
independent solver provenance.

This remains the 013 straight-cantilever nodal benchmark: no native beam element
force/stress recovery, buckling, torsion, general frames or shell capability is
added. External work is compared to the analytical reference; no independent
native element strain-energy integration is claimed. The view and CSV contain
native nodal values, not inferred beam stresses.

## Validation

The development suite: **460 passed, 21 skipped**, including all 22 Tk workflows.
It runs under a virtual X display, with Tk finalizer warnings
treated as errors. Tests cover 013 compatibility, solver execution forbidden on
reopen, portability after deleting the original, native F06/JSON correspondence,
checksum and semantic tampering, unsafe paths, symlinks, invalid provenance,
copy failure cleanup, CSV constraints, tiny energy checks and plotted native
coordinates. The real Tk review workflow covers open/copy/CSV, preserving the
main case, rejecting an invalid replacement and clearing stale review exports.
The UI and beam plot were visually inspected.

The six existing real MYSTRAN acceptance cases now also reopen/copy/export their
actual native results with further solver execution forbidden. Native MYSTRAN
is not available in the Linux development environment; those acceptance cases
remain Windows checks. Source-format fixture results are not native acceptance.

## Windows checkout, tests and launch

Close ANVIL before updating.

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-014-beam-review
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-014-beam-review
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
$env:ANVIL_GMSH_TEST = "1"

& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_beam_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native beam/review acceptance failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m pytest -W error::pytest.PytestUnraisableExceptionWarning
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
& .\.venv\Scripts\python.exe -m anvil
```

Expected targeted result: **6 passed**, now including verified reopen, portable
copy and CSV checks for each actual native run.

Desktop acceptance:

1. **Beam benchmark → Open beam run**: choose an existing passing 013 check folder.
   Inspect Summary, Native nodal values and Beam view. Change deformation scale;
   confirm the native grid polyline updates and units remain metres/radians.
2. **Save portable run** to another parent folder and export node CSV outside
   the source. Close/reopen the portable folder. Optionally clear the configured
   solver path to confirm review requires no executable; restore it for new solves.
3. Change a recipe field. Confirm the previous review clears and exports disable.
   Load the saved folder again. Confirm the main membrane case remains unchanged.
4. Run a fresh native benchmark and confirm its passing result opens automatically
   in review. Keep failed-run diagnostic folders if any native check fails.

Next: native beam end-force and stress recovery with explicit sign/frame checks,
then broader frame contracts and shells. Elmer thermal/structural and coupling
remain later stages in [BUILD_PATHWAY.md](BUILD_PATHWAY.md).
