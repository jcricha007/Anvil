# ANVIL 013 — straight cantilever bending benchmark

Version 0.13.0 extends the existing MYSTRAN integration with a separate,
experimental CBAR/PBAR beam benchmark. PR147 / 012 geometry generation is merged
as reported by the user. SolidsPy, MYSTRAN and direct Gmsh remain the integrated
repositories; this increment adds no runtime dependency.

## Scope and interface

`BeamCantilever` schema 1.0 defines a straight beam in the XY plane, clamped at
the origin, with a solid rectangular section, isotropic E/nu, mesh count, angle,
and local axial force N, transverse force P and end moment M. Local x follows the
beam axis; local y is its in-plane normal; positive Rz/M is counterclockwise.
Section height h lies along local y, width b along local z:

- A = b h.
- I1 = integral y² dA = b h³/12: in-plane bending about local z.
- I2 = h b³/12: out-of-plane bending property.

The exported model fixes basic uz, rx and ry at every grid and all six DOFs at
the root. No torsion is exposed; PBAR J=0 is explicit with all corresponding
rotations suppressed. CBAR orientation vectors point along local y. There are no
releases, offsets, distributed loads, arbitrary frames, buckling or shell elements.
The recipe is separate from membrane `AnalysisCase` and `AnalysisResult` 1.0.
Existing membrane solve/study/review flows remain available.

**Beam benchmark** in the desktop header opens a separate editor with open/save,
closed-form reference, input export and asynchronous native check actions.
Changing inputs clears the displayed result. It retains the main workbench case.
A native job disables its inputs and retains its bounded worker until completion,
including if the application closes. A passing result is a nodal benchmark pass;
it does not certify native element stress or end-force recovery.

Public API: `BeamCantilever`, `RectangularBeamSection`, `beam_reference`,
`render_beam_deck`, `export_beam`, `check_mystran_beam`.
CLI: `schema beam`, `beam-reference`, `export-mystran-beam`, `check-mystran-beam`.

Beam export folders retain input JSON, native deck, closed-form reference and
source manifest. Native checks add raw reports, six-DOF nodal JSON, executable
hash/version, checks, print-rounding diagnostics and artifact hashes in
`beam-check.json`. The source manifest continues to describe the input export;
the beam check report records execution and acceptance. These are separate from
membrane run archives: **Open run** / `inspect-run` do not read beam folders yet.
No native executable is installed or downloaded automatically.

## Reference mathematics and traditional FEM verification

For a straight cantilever of length L, station x, constant E/A/I, with tip N/P/M:

- u(x) = N x / (E A).
- v(x) = P x² (3L-x)/(6 E I) + M x²/(2 E I).
- theta(x) = P x (2L-x)/(2 E I) + M x/(E I).
- Root reactions in local axes: -N, -P, -(P L + M).

`shear_factor=0` selects Euler–Bernoulli. For positive k, the shear-flexible
reference adds P x/(k G A) to v, with G=E/[2(1+nu)]. Theta remains the section
rotation, not the slope including transverse shear. Both PBAR K1/K2 are explicit;
MYSTRAN uses zero factors for absent transverse shear flexibility. The supplied
rectangular shear-flexible example uses k=5/6.

The independently integrated reference strain energy is:

U = [N²L/(EA) + (P²L³/12 + L(M+PL/2)²)/(EI) + P²L/(kGA)] / 2,

omitting the final term for k=0. Native external work is
[N u(L) + P v(L) + M theta(L)]/2, checked against that reference; it is not an
independent native element strain-energy integration.

Unit tests independently assemble the conventional 2-node frame stiffness
matrix with axial and bending DOFs, optionally the standard shear-flexible phi
correction, clamp the root and solve the reduced matrix. They compare all nodal
values and energy to the closed forms for two theories and three beam angles.
That small verification matrix exists only in tests; production FE solving stays
in the separately installed upstream MYSTRAN executable.

Native checks compare every grid's local axial/transverse translation, global Rz,
SPC force/moment, fixed and suppressed DOFs, global force/moment balance and work.
F06 prints ES14.6 nodal values. Translation errors gate excess beyond propagated
print rounding under the global-to-local rotation; raw errors are retained.
Other checks use relative tolerance 1e-5. Invalid, incomplete, nonfinite or fatal
native output fails with retained diagnostics; no reference result substitutes
for a failed solver execution.

Recipe limits: 2–200 elements (existing F06 reader requires at least three grids),
length 1 mm–1 km, section dimensions 10 µm–10 m, length/max-section ratio
0.1–10000, shear factor either zero or 0.01–1. Loads must be nonzero and reference
energy at least 1e-24 J. A 33-station reference check limits translations to 5% of
length and section rotations to 0.1 rad. These bounds serve this linear benchmark;
they are not strength, slenderness, stability or design acceptance criteria.

Primary implementation references at the previously pinned upstream source:
[PBAR reader](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_PBAR.f90),
[CBAR reader](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_CBAR.f90),
[BAR1 formulation](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/EMG/EMG3/BAR1.f90).
Generated 0°, 37° and -90° decks were also parsed, validated and cross-referenced
with pyNastran 1.4.1 in a separate development environment. That is a deck-reader
audit, not native MYSTRAN acceptance; pyNastran is not an ANVIL dependency.

## Validation and Windows acceptance

Development suite with a virtual X display: **426 passed, 21 skipped**, including
all 21 real Tk workflows and actual Gmsh geometry checks. Tk unraisable-finalizer
warnings were treated as test errors. Skips are 21 native MYSTRAN tests, including
six new CBAR cases. Windows native beam and desktop acceptance remain pending.
Source-format fixtures test native routing and rejection; they do not execute
MYSTRAN. No native bending pass is claimed before these acceptance tests run.

### GUI worker lifetime regression

Unreachable Tk variables/images can survive in reference cycles after their
widgets close. If a numerical thread triggers collection, their finalizers call
Tcl from that worker and can stall a solve or emit `main thread is not in main
loop`. Shared `background.start_background` collects existing cycles on the main
thread before starting a job. Solver/study/geometry/beam workers capture data,
queues and cancellation Events without retaining the widget owner. Normal
cyclic collection remains enabled.

A real Tk regression deliberately leaves a variable in an unreachable cycle and
forces collection inside a solver job. It failed before this change because the
worker ran the finalizer; it now confirms finalization on the UI thread. The
reported failed-study/retained-result workflow also passes with its original
30-second deadline. All 21 GUI tests pass with finalizer warnings treated as
errors. Native Windows verification remains required.

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-013-beam-benchmarks
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-013-beam-benchmarks
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
$env:ANVIL_GMSH_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_beam_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native beam acceptance failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }

& .\.venv\Scripts\python.exe -m anvil check-mystran-beam .\examples\beam-cantilever.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Beam check failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m anvil
```

Expected targeted result: **6 passed**, covering axial force, transverse Euler–
Bernoulli bending, pure moment, rotated combined loads, short shear-flexible beam,
and a rotated beam with reversed transverse force. Keep the PR draft until the
native tests and desktop acceptance pass.

Desktop: click **Beam benchmark**, open `examples/beam-cantilever.json`, compute
Reference, then Run MYSTRAN check with executable blank to use the environment.
Confirm `beam_check_passed`; open and repeat `beam-shear-flexible.json`. Save and
reopen a modified beam recipe. Export a deck and confirm it reports export only.
Changing an input must clear the old pass. Closing the dialog must retain the
main workbench case and result.

On a native failure, retain the printed diagnostics directory and share
`beam-check.json`; if parsing/formatting failed, also retain `native/model.F06`,
`native/model.ERR` and `model.bdf`. Later work will add native beam end-force/stress
recovery and verified beam review archives, then general frames and shells.
