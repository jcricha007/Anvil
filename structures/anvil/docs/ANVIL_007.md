# ANVIL 007 — experimental native MYSTRAN acceptance checks

Version 0.7.0 adds a headless native runner and strict nodal report readers for
**MYSTRAN 19.0.0**, using the existing 006 XY membrane input bridge. Case/result
schema 1.0 remains unchanged. The desktop retains only Plate builder, Mesh
project and Mesh study as its input tabs.

**This is an experimental acceptance path, not an enabled solve backend.**
`solve_case` and ordinary desktop solving still use SolidsPy. A passing native
check covers that case's displacement, SPC reactions and external-work energy,
not native element stresses, native strain energy, or general element equivalence.
Native Windows acceptance has not been run in the development environment.

## Commands and public API

```text
python -m anvil check-mystran examples/tension.json --executable <binary> --output runs
python -m anvil check-mystran-project examples/l-bracket-mesh-project.json --executable <binary> --output runs
```

The executable can instead be selected with `ANVIL_MYSTRAN_EXECUTABLE`. There is
no automatic PATH search, download, installation, solver discovery on import, or
native execution when viewing the integration inventory. A normal ANVIL install
and the input exporter do not require MYSTRAN.

```python
from anvil import check_mystran
from anvil.io import read_case

checked = check_mystran(read_case("examples/tension.json"), "runs",
                       executable=r"C:\path\mystran.exe", timeout_s=120)
assert checked.report["passed"], checked.directory
```

The check requires the optional pinned SolidsPy backend for its reference solve.
Nonzero resultant nodal loading is required in this increment. Geometry,
material, supports and project/case association are validated before native
execution. Input-format precision checks from 006 still apply. A numerical
mismatch returns `passed=false`; the CLI exits 2. Process, version, missing-file
and malformed-output failures raise `NativeCheckError` and the CLI exits 2,
with a path to retained diagnostics. A successful check exits 0.

## Execution and output contract

Each check creates `runs/mystran-check-<UTC>-<unique-id>/` with:

- `inputs/mystran-.../`: unmodified 006 input export, including case, deck, ID map,
  input manifest and optional matching mesh project.
- `reference-result.json`: the validated SolidsPy reference, clearly named as such.
- `native/model.bdf`: the exact exported deck passed to MYSTRAN.
- `native/version.stdout.log`, `version.stderr.log`, `solve.stdout.log` and
  `solve.stderr.log`, plus the generated F06, any retained PCH and other native files.
- `native-nodal.json`: grid-ordered six-component displacement and SPC force
  arrays, only after complete native output has been read successfully.
- `native-check.json`: status, checks, case digest, executable path/hash, reported
  version, application version, process-attempt/execution/completion flags and
  payload checksums. On failure it records the error and hashes retained files
  within the size limit; oversized diagnostic files are listed separately.

The nested input manifest still describes an input export; the top-level native
check report describes execution. The check is not a solved-run archive and is
not accepted by `inspect-run` or Open run as a native stress solution.

The runner uses an absolute executable path, positional `model.bdf`, `shell=False`
and closed stdin. `--version` is probed first with at most 10 seconds. Only the
exact reported 19.0.0 profile is accepted. The executable is hashed before and
after the check. The official Windows release hash is recorded as a match flag;
other builds reporting this version can be checked, but are not certified by it.

The native working directory is unique. The child environment directs
`MYSTRAN_directory` to that directory, with no user MYSTRAN.INI copied in, so a
user's unrelated DEFDIR/initialization settings are not inherited. BLAS/OpenMP
thread-count environment variables are set to one for the child process. The default solve timeout
is 120 seconds; `--timeout` permits a finite positive value up to 3600 seconds.
The runner monitors 64 MiB per file and 512 MiB total work-file limits, terminating
the native process on timeout or size overflow. These are polled disk limits,
not operating-system quotas or a sandbox. Raw failure artifacts are retained.

A zero exit code alone is insufficient: require one case-insensitively matched
F06, its normal end-of-job marker, no fatal diagnostics and complete supported
nodal displacement output. A retained PCH, if present, is strictly read and must
agree with the F06 data. Upstream fatal paths can use Fortran STOP without a
nonzero exit status, so the completion and diagnostic checks are necessary.

## Nodal interpretation and mathematical checks

The primary reader targets the retained F06 `WRITE_GRD_PRT_OUTPUTS` tables for
static subcase 1. It recognizes the spaced DISPLACEMENTS and SPC FORCES headings,
requires GRID/COORD/T1–R3 columns, and reads the fixed layout
`7X, I8 grid, 1X, I8 coordinate, 6A14`. All coordinates must be basic frame 0.
Every displacement grid must appear exactly once.

Upstream `WRITE_OGEL` suppresses zero SPC-force rows in F06. Missing SPC rows
therefore become zeros, then the full reaction comparison and global equilibrium
checks must pass. This is limited to that documented sparse table behavior;
missing displacement rows are errors. Unknown/duplicate IDs, malformed widths,
nonfinite fields, other frames/subcases and duplicate tables are rejected.

The pinned source initializes `PCHSTAT` to DELETE, while the refactored output
request helper does not reset it to KEEP. Therefore the runner must not depend
on the punch file surviving normal close. If retained, the secondary reader uses
`WRITE_GRD_PCH_OUTPUTS`: `$DISPLACEMENT OUTPUT` and `$SPCF OUTPUT`, two physical
80-column lines per grid, six ES18.6 values and I8 line counters. It requires
all grids in both sections, real output and subcase 1. Counters are not result
components. Any retained PCH must agree with F06 within rounding precision;
it is not silently preferred over a conflicting report.

The mapping remains ANVIL index i -> grid i+1. Unrequested element tables are
ignored; no native stress or strain values are extracted.

F06 and PCH carry seven significant figures. The per-case comparison tolerance is
**1e-5**, rather than treating rounded text as full-precision FE output:

- Max nodal ux/uy discrepancy, normalized by max absolute reference displacement.
- Max in-plane SPC force discrepancy, normalized by the sum of nodal force norms.
- Global force and moment balance, with moment scaled by span times force scale.
- Zero supported displacement and zero SPC force on free in-plane DOFs.
- Zero out-of-plane/rotational displacement and reaction, using displacement,
  force, span and moment scales consistently.
- External-work energy `0.5 * sum(F dot u)` compared with the SolidsPy strain
  energy. This derives energy from native displacement; it is not a parsed native
  element energy or an independent native stress check.

All comparison metrics must be finite and within tolerance. A pass does not
prove mesh convergence, small-displacement validity or native stress accuracy.
Duplicate load consolidation uses the 006 compensated sum; severely cancelling
inputs can expose differences from order-dependent reference accumulation and
will fail the comparison rather than being accepted silently.

## Primary upstream references

The [19.0.0 tag](https://github.com/MystranSolver/MYSTRANSolver/tree/19.0.0)
points to source commit `3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f`.
Read to establish this contract:

- [MYSTRAN main: --version, version banner and normal completion marker](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/MYSTRAN.f90)
- [Command-line argument](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/READ_CL.f90) and [input filename handling](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/READ_INPUT_FILE_NAME.f90)
- [INI directory](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/GET_MYSTRAN_DIR.f90) and [INI filename lookup](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/GET_INI_FILNAM.f90)
- [Output filenames](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/MAIN/MYSTRAN_FILES.f90)
- [Printed nodal writer](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/WRITE_GRD_PRT_OUTPUTS.f90),
  [subcase headers](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/WRITE_SUBCASE_EIGENVEC_HEADER.f90),
  [default PCH close status](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/Modules/IOUNT1.f90),
  [output target computation](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK1/L1A-CC/COMPUTE_OUTPUT_TARGETS.f90) and
  [file close handling](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/UTIL/CLOSE_OUTFILES.f90)
- [Nodal punch writer and exact format statements](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/WRITE_GRD_PCH_OUTPUTS.f90)
- [Fatal exit handling](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/UTIL/OUTA_HERE.f90)
- [Official 19.0.0 release](https://github.com/MystranSolver/MYSTRANSolver/releases/tag/19.0.0)

The release metadata reports Windows asset SHA-256
`0180714701e387a735682cdcc7c90c2d9c76a199769440f36052672fd8722e68`.
No binary or upstream source is bundled in ANVIL. Optional native builds remain
separate from the Python application and its host-independent API.

## Validation status

Local headless suite: **244 passed, 14 skipped** (11 Tk display tests and 3 real
native tests). Strict F06/PCH reader tests use explicitly synthetic source-format records;
mocked native workflow tests test orchestration, not MYSTRAN. Separate real Python
child processes test closed stdin, environment isolation, captured logs, nonzero
exit, timeout termination and output growth failure.

The three actual native tests require `ANVIL_MYSTRAN_EXECUTABLE`; none substitutes
a mock for a missing binary. They cover exact tension/Poisson contraction with
support loads, cantilever displacement/reaction/work/equilibrium, and an imported
L-bracket project. They remain **pending on Windows**, not passed by inference
from unit tests. No native executable was available in the Linux development
environment. Native stress recovery and full-backend activation remain future work.

## Windows acceptance

From PowerShell, update and run the ordinary suite first:

```powershell
cd C:\src\Anvil
git fetch origin
git switch agent/anvil-007-native-checks
git pull --ff-only origin agent/anvil-007-native-checks
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
```

Install the pinned standalone executable outside the repository, verify the
release hash, then run the actual native acceptance tests:

```powershell
$mystranRoot = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0"
New-Item -ItemType Directory -Force -Path $mystranRoot | Out-Null
$mystranExe = Join-Path $mystranRoot "mystran.exe"
if (-not (Test-Path $mystranExe)) {
    Invoke-WebRequest -Uri "https://github.com/MystranSolver/MYSTRANSolver/releases/download/19.0.0/mystran-19.0.0-windows-x86_64.exe" -OutFile $mystranExe
}
if ((Get-FileHash $mystranExe -Algorithm SHA256).Hash.ToLowerInvariant() -ne "0180714701e387a735682cdcc7c90c2d9c76a199769440f36052672fd8722e68") {
    throw "MYSTRAN release hash does not match. Do not run this file."
}
$env:ANVIL_MYSTRAN_EXECUTABLE = $mystranExe
& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_native_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native acceptance failed; retain the printed diagnostic folder." }
& .\.venv\Scripts\python.exe -m anvil check-mystran .\examples\tension.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native tension check failed." }
& .\.venv\Scripts\python.exe -m anvil check-mystran-project .\examples\l-bracket-mesh-project.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native project check failed." }
```

Expected native acceptance: **3 passed, no native skips**, then each CLI check
prints `nodal_check_passed` and its check directory. If a test/check fails, keep
the diagnostic folder. Inspect `native-check.json` and `native` logs/F06/PCH;
do not relax the comparisons or classify a mismatch as a passed native solve.

The environment variable applies to this terminal session. Keep using the normal
desktop launch for SolidsPy analysis; native check results do not replace its
contours or saved results in this increment.
