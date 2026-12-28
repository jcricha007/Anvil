# ANVIL 005 — Portable setup and saved-result review

ANVIL 0.5 adds a solver-independent exported-run reader, desktop result reopening,
clearer mesh/project loading, native Tk fonts, and stable nearly constant history
axes. No solver or case/result contract changes are introduced. Only SolidsPy
remains implemented; [integration decisions](REPOSITORY_DECISIONS.md) and the
[macOS setup guide](MACOS_SETUP.md) distinguish planned backends from working code.

## Reopen a run

Use **Open run** in the header and select one exported run folder, containing
`manifest.json`, `case.json`, `result.json`, `summary.json`, `nodes.csv`,
`elements.csv`, and optionally `mesh-project.json`. The reader checks:

- Supported manifest schema, exact supported payload filenames and SHA-256 values.
- Every listed payload's presence and byte hash, including the CSV files.
- Typed SI case/result/summary contracts, array lengths and case identity/digest.
- Manifest application/backend versions against the archived result.
- Recomputed summary values/locations and result maxima against the saved data.
- The optional mesh project compiles to the solved case.

Summary comparison permits small floating-point differences across platforms
(rtol 1e-10, atol 1e-14) and preserves historical warning wording. It does not
rerun the solver. The result's original application/backend version records stay
unchanged. These hashes detect accidental changes; they are not a digital
signature or an independent revalidation of every physical result.

Payloads are limited to 64 MiB each and the manifest to 64 KiB. Linked payloads
are rejected. Only the supported fixed filenames are opened; a manifest cannot
request arbitrary paths or URLs. The current reader accepts 002-and-later single
runs with a summary. A 001 run without a summary needs its case reopened and
solved again. A full-study root gives guidance to select one child run under
`levels/`; full-study history reopening is outside this milestone.

Opening a valid run replaces the current case/result and clears any old study
recipe. It restores the recorded support-band distance and optional project
builder. A failed read leaves the current analysis unchanged. Case edits still
clear results. A background solve that belongs to an older case is discarded
using the existing revision guard.

```bash
python -m anvil inspect-run /path/to/exported-run
python -m anvil inspect-run /path/to/exported-run/manifest.json
```

`inspect-run` verifies and prints the stored summary and version information;
it does not import Tk, Matplotlib or a solver backend. CLI failures return 2.
The public API is equally usable by a future Oxcart host:

```python
from anvil import read_run

loaded = read_run("exported-run")
case, result = loaded.case, loaded.result
print(loaded.summary.max_abs_ux_m)
```

## Mesh/project file routing

The desktop mesh import button now recognizes either a raw Gmsh `.msh`, saved SI
mesh JSON or mesh-project JSON. Both mesh/project buttons preserve a project's
material, thickness, named supports and loads. JSON is never rescaled by the
source-unit selector. Raw Gmsh still requires explicit source units.

Routing validates the selected document strictly. A malformed project is not
retried as a bare mesh, which could drop conditions. Case JSON, study requests,
results and manifests receive guidance to the appropriate workflow instead of
the earlier mesh/setup-extra and nodes/triangles-missing error cascade. Existing
CLI mesh/project commands keep their explicit input contracts.

## History axes and native fonts

Previously, Matplotlib could show additive offsets and amplify differences near
machine roundoff, such as a constant 2 MPa tension patch appearing to have a steep
stress trend. For a history whose range is <=1e-9 of its magnitude, the plot now
uses at least a +/-2% display margin around the data (or +/-1e-6 for all-zero
series, in the displayed unit). Additive offsets are disabled. Data, relative
changes, acceptance criteria, CSV and JSON are unchanged; meaningful varying
histories retain normal autoscaling. Scientific multiplicative notation remains
available for very large/small values.

Workbench fonts use Tk's platform default and fixed-width families instead of
assuming Windows-only family names. File filters list `.msh` and `.json`
separately for native dialogs. These changes improve portability but do not
constitute completed macOS desktop acceptance.

## Acceptance

1. Run the full test suite using the [macOS guide](MACOS_SETUP.md) or the existing
   Windows environment. Run the imported tension study and inspect flat history.
2. Import `examples/tension-mesh-project.json` using the general import button;
   build and solve. Verify support/load assignments remain intact.
3. Export the run, open a different case, then **Open run** on the saved folder.
   Confirm the result is restored without solving, its filter distance and project
   are restored, and its original version appears in the status line.
4. Try a modified copy of an exported payload. Opening must report a checksum
   mismatch and leave the current case/result intact. Retain the original folder.
5. Edit the restored case and verify the result clears. Export a new solved run
   without overwriting the old archive.

Tests cover plain/project runs and historical version retention, cross-process
solver-free reading, checksum and semantic mismatches, document routing,
nonfinite fields, unsupported payload names, linked/missing files, read limits,
CLI output and nearly constant/variable history axes. Desktop tests cover opening
an exported result without calling the solver and preserving assignments through
the import button. They skip without a display. No new dependency or automatic
CI trigger is added; existing manual-only acceptance remains unchanged.
