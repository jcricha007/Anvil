# ANVIL 009 — selectable native MYSTRAN solves

Version 0.9.0 adds `mystran` beside the default `solidspy` backend in the shared
service, desktop and case/project solve commands. There is no reference solve,
SolidsPy import, fallback, new stiffness implementation, or schema change in the
native solve path. The existing comparison commands still explicitly use SolidsPy.

## Supported contract and checks

The input remains linear static XY plane stress with CCW TRI3 elements, one
isotropic material, uniform thickness, nodal forces and zero prescribed supports.
Assembled nodal loading must be finite and nonzero. Bending, shells, solids,
thermal response and other MYSTRAN capabilities are outside this contract.
Mesh studies still run SolidsPy; the desktop study button states this explicitly.
The Solver selection applies to the single-case Solve button.

The supported executable/version, deck cards, F06 table shapes, fiber convention,
local axes and engineering shear convention are the same as
[008](ANVIL_008.md). No new upstream format is assumed. The user's Windows
MYSTRAN 19.0.0 run passed all four 008 element benchmarks and the L-bracket
comparison before this increment. The new direct service/CLI path must also pass
its real native acceptance tests; fixture tests do not establish this.

Each direct solve reads native displacements, SPC forces and paired fiber
stress/strain output. Native tensors rotate to global XY and equal-face values
are averaged after checking face agreement. The native fields are retained;
textbook operators only check them:

- Kinematics: engineering strain `epsilon = B u`, with a propagated native
  print-rounding allowance applied componentwise before thresholding.
- Plane-stress constitutive relation: `sigma = D epsilon`.
- Internal force: sum `thickness * area * B.T * sigma` into the input node DOFs;
  compare free residuals and supported reactions.
- Energy: `0.5 * sum(thickness * area * sigma : epsilon)` versus `0.5 * f.T * u`.
  Engineering shear makes the third contraction term `tau_xy * gamma_xy`.
- Fiber locations, agreement of membrane faces, zero transverse components,
  native von Mises consistency, zero fixed/inhibited motions and free SPC forces,
  and global force/moment equilibrium.

Nodal checks keep the 007 relative tolerance `1e-5`. Element/physical checks use
`5e-5` for six-significant-figure native text. Direct-solve stress and strain
normalization uses the native global field maximum; force normalization uses the
sum of applied nodal force magnitudes; energy normalization uses the greater
absolute native integrated energy and external work. Tiny positive floors avoid
zero division. Reference comparisons, when explicitly requested, additionally
use reference field scales. These are consistency thresholds, not accuracy
bounds or a stress-convergence criterion. Sharp-corner stress singularities
remain mesh-sensitive.

## Host and desktop

```python
from anvil import solve_case
from anvil.backends.mystran import MystranBackend

# Uses ANVIL_MYSTRAN_EXECUTABLE; diagnostic parent defaults to ./runs.
result = solve_case(case, backend="mystran")

# A larger host can own the executable, time budget and diagnostic location.
result = solve_case(case, backend=MystranBackend(
    executable="/absolute/path/to/mystran",
    timeout_s=120,
    diagnostics_root="native-diagnostics",
))
```

The adapter imports no SolidsPy or GUI. Native solving needs only core package
dependencies. Comparison commands and existing mesh studies need the SolidsPy
extra. Importing ANVIL or asking for inventory does not probe or launch a binary.
The inventory records MYSTRAN as implemented with availability `not_probed`;
version/executable usability is checked on an explicit solve.

The desktop keeps its three input tabs. Select `mystran` in Solver, choose the
native executable or use the environment variable, then click Solve. Selection
controls are disabled during the background job. Existing case-revision checks
discard stale results. Contours, reporting, Export run and Open run work through
the same result contract. The summary and completion status identify the actual
result backend, independently of the next-solve selection.

## Diagnostics and archives

A direct solve creates a unique `mystran-solve-<timestamp>-<id>` folder under the
configured diagnostic parent (CLI `--output`, desktop `./runs`). It retains the
input export and deck, raw native files, version/solve logs, parsed nodal and
fiber data, native-result JSON on success, and `native-check.json` with binary
hash/version, physical-check metrics and payload hashes. Report kind is
`mystran_solve`; successful status is `solve_passed`. No reference-result file or
cross-solver error metric is emitted for a direct solve. Failure retains the
folder and reports its path; it does not return a solved result or silently
select another solver. A candidate diagnostic field file can exist on failure.

The established process isolation, no-shell invocation, INI/environment isolation,
version/hash checks, size limits, fatal-output detection and time bounds are
shared with 007/008. Native warnings and the diagnostic path enter result warnings.
A passing CLI solve additionally writes an ordinary portable run archive next
to the diagnostic folder, including the source project for `solve-project`.
Desktop Export run performs that ordinary export explicitly. Ordinary run archives
remain reopenable without an installed solver; raw native diagnostics stay in
the separate diagnostic folder and should be retained for native troubleshooting.
Moving a portable run does not move the path mentioned in its diagnostic warning.

## Validation and Windows acceptance

Fixture tests use an independently calculated axial tension/Poisson solution,
source-format output and a mocked process. They block SolidsPy imports/reference
calls, exercise native service/CLI/project routing and archive reopen, and reject
corrupted stress, strain, faces, fiber locations, von Mises, transverse components,
reactions and fixed/rotational motion. Existing process-fault and reference-check
tests continue to cover the shared runner.

Five optional native tests execute actual MYSTRAN through the service:
tension with cyclic local axes, exact engineering shear, cantilever, L-bracket,
and the 192-by-48 cantilever that exposed fine-mesh print cancellation.
They forbid reference solves and SolidsPy imports, check analytical tension/shear,
and export/reopen results. They skip unless the executable variable is set.
Local full-suite validation after the print-precision correction: **284 passed, 24 skipped**; `compileall` passed.
The skips are 12 Tk workflows and 12 native tests (3 nodal, 4 element, 5 direct backend).
The Linux development environment has no native binary or Tk display; local
fixture results must not be described as real native or desktop acceptance.

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-009-mystran-backend
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-009-mystran-backend
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain native diagnostics." }

& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_backend_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native backend acceptance failed; retain diagnostics." }

& .\.venv\Scripts\python.exe -m anvil solve-project .\examples\l-bracket-mesh-project.json --backend mystran --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native project solve failed." }

& .\.venv\Scripts\python.exe -m anvil
```

Require **5 passed**, no skips, for the targeted native backend suite. The CLI
must print `backend: mystran` and a run directory. In the desktop, use Open run
on that printed directory and review native displacement and von Mises contours.
Then select `mystran`, click Solve, Export run and reopen the export. Switch to
`solidspy` and solve the same case to verify both selections. Native acceptance
on macOS remains separate; no Windows executable is bundled for Mac use.


## Fine-mesh native print precision

A Windows 192-by-48 cantilever completed normally and passed every check except
the original raw kinematic metric, which was `0.00041710266301499575`.
Reformatting a consistent SolidsPy solution into the pinned MYSTRAN F06 field
precision reproduced that discrepancy exactly, without executing MYSTRAN.
This establishes a reproducible output-quantization failure of the old check;
it does not replace rerunning the actual native acceptance tests.

The pinned upstream [WRITE_GRD_PRT_OUTPUTS](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK9/L91/WRITE_GRD_PRT_OUTPUTS.f90)
uses [FMT_ES14_6](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/UTIL/FMT_ES14_6.f90)
for nodal displacements: six fractional mantissa digits, seven significant digits.
Fiber strains use ES13.5, six significant digits, as documented in 008.
Subtracting neighboring rounded displacements and dividing by small element
lengths amplifies the output quantization when forming `B u`.

For each printed nonzero value with decimal exponent `q` and `d` fractional
mantissa digits, use half a last printed digit: `delta = 0.5 * 10**(q-d)`.
Exact printed zeros receive zero allowance. Propagate displacement allowances
with `abs(B) @ delta_u`, and local fiber strain allowances through the absolute
engineering-strain rotation matrix and face average. Add only a machine-precision
allowance for the small matrix products. Gate each component's positive excess
`max(abs(epsilon_native - B*u_printed) - propagated_bound, 0)`, normalized by the
existing strain scale, against the unchanged `5e-5` threshold. The accepted
metric is now `kinematic_excess_relative`; the report's `rounding_diagnostics`
retains `kinematic_raw_relative`, the maximum propagated bound and format names.
A maximum bound is diagnostic only: subtraction uses each component's own bound.
No displacement or element field is reconstructed or replaced. Other checks and
tolerances are unchanged. The allowance covers native printing precision, not
solver, discretization, geometry or modeling errors.

Regression tests cover decimal exponents/zero/decade carry, engineering strain
rotation, a 96-by-24 cantilever whose raw discrepancy exceeds the former limit
and a changed free-node displacement that still fails the corrected check.
The real native suite also includes the exact reported 192-by-48 mesh. Failure
messages now name the failed physical metrics and retain the diagnostic path.
