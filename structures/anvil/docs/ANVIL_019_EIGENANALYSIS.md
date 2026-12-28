# ANVIL 019 — modal and linear buckling analysis

Version 0.19.0 adds native CalculiX 2.23 eigenanalysis to ANVIL's standalone
3D workbench, CLI and reusable services. This development track focuses on
ANVIL fidelity; Whisper linking and shared project execution are deferred.

## Supported analyses

| Analysis | Native procedure | Result |
| --- | --- | --- |
| Constrained unloaded modal | `*FREQUENCY` with explicit density | Real undamped natural frequencies in Hz and normalized shapes |
| Linear elastic buckling | `*BUCKLE` with reference dead forces inside the step | Signed multipliers of the entire reference load pattern |

The supported model is one connected, isotropic, small-strain C3D10 solid with
supports restraining all six rigid-body motions. `SolidEigenRequest` wraps a
validated SI `SolidCase`, requests 1–20 modes and retains the original static
case schema. At least two more free DOFs than requested modes are required.
Modal analysis requires positive density in kg/m³ and no load records; clear
loads explicitly. Buckling requires nonzero nodal or consistent surface total
forces; pressure/follower loads are rejected in this initial scope.

Buckling first retains a separately checked static solution of the exact
reference case. There is no independent fixed prestress/base-load pattern.
Negative factors that pass the same eigenpair checks retain their sign and refer
to reversing the reference loads. A reversed-load native spectrum on this host
failed the matrix checks and was rejected; job completion alone is insufficient.
Factors are not safety factors or nonlinear collapse loads. Free-free modes,
prestressed modes, damping, harmonic/transient response, nonlinear materials,
contact and large deformation remain later qualification milestones.

## Native evidence and numerical checks

CalculiX performs all production eigenvalue solves. A second native
`SOLVER=MATRIXSTORAGE` job retains sparse stiffness and mass (modal) or stress
stiffness (buckling), with the exact free-DOF map. Original ANVIL readers bind
DAT eigenvalues and complete mode vectors to FRD geometry, topology and shapes.
Checks cover requested IDs/counts, finite values, fixed DOFs, sparse eigenpair
backward error, Rayleigh quotient, metric orthogonality and modal frequency
identities. Buckling reference displacement must reproduce the checked static
solution. No Python eigensolver substitutes for native output.

Backward error must be at most 2e-6; other eigen consistency checks use 2e-4.
These checks establish algebraic consistency with native exported matrices,
not independent FE accuracy. Independent beam limits and mesh refinement
qualify the demonstrated physics separately.

Native stages use bounded shell-free execution, cancellation, version and
executable-hash checks, retained logs and isolated short Windows working paths.
The timeout is per native stage (default 300 s, maximum 3600 s), not per entire
buckling workflow. Matrix exports may hit output budgets before mesh budgets.
Failed/cancelled runs retain diagnostics and cannot open as checked results.

Reopening recomputes results from native artifacts, verifies file hashes and
binds decks to requests. Buckling also hashes its nested static report.
Copy/CSV/VTU operations preserve the original archive. Checksums provide
integrity, not proof of authorship. Reopening requires qualified Python analysis
dependencies but never executes a solver. Native short-block fixtures replay
real formats and algebraic evidence; they are not the slender-beam benchmark.

Native procedure reference: [CalculiX 2.23 manual](https://dhondt.de/ccx_2.23.pdf),
sections 7.5 and 7.63. No upstream solver source is vendored by this batch.

## 3D workbench

1. Generate/import a volume mesh and assign supports.
2. Open **5 Eigenanalysis and mode shapes**; select **Modal** or **Linear buckling**.
3. For modal, enter density and **Clear loads (keep supports)**. For buckling,
   assign the reference dead-force pattern using the existing load controls.
4. Choose mode count and per-stage timeout, then **Solve selected analysis**.
   **Solve model** on the files page also uses the selected analysis.
5. Select a result mode and normalized component. Set display amplitude in m,
   animate/pause or use stationary clipping/sections. Surface animation updates
   cached points in place with a two-second display cycle, not physical frequency.
6. Save/open the eigenanalysis model, reopen a checked run, or export CSV/VTU.

Shapes are dimensionless and normalized to maximum nodal vector magnitude one.
Sign/amplitude are arbitrary. Display amplitude is a visualization choice, not
predicted displacement. Static stress controls are disabled for eigen review;
normalized shapes are never labeled as physical displacement or modal stress.
Changing model/material/density/supports/loads invalidates review and animation.
Repeated modes may rotate within their eigenspace; equal mode numbers across
meshes do not establish physical mode identity.

CSV contains summaries and normalized nodal vectors; VTU contains one selected
mode and its frequency/factor metadata. Physical modal mass is integrated from
mesh and density. Modal participation/effective mass is not qualified here.

## Analytical acceptance

The three-mesh cantilever is 0.5 × 0.03 × 0.02 m, E = 70 GPa, nu = 0.3,
density = 2700 kg/m³. First bending frequencies in each transverse direction are
compared with Euler–Bernoulli beam limits. Buckling uses a fixed-free Euler
column with a 1000 N compressive reference pattern. Shape MAC, density scaling
and force scaling supplement refinement checks.

| Check | Recorded native result |
| --- | --- |
| Maximum refined frequency difference from beam limits | 0.343% |
| Maximum refined buckling-factor difference from Euler limits | 0.347% |
| Maximum change between last two meshes | 0.109% |
| Minimum analytical transverse shape MAC over the batch | 0.9999908 |
| Fourfold density: frequency halves | Relative discrepancy 1.02e-7 |
| Doubled reference force: factor halves | Relative discrepancy 3.22e-7 |

Thresholds are 3% frequency, 4% buckling, 1.5% final mesh change, MAC > 0.99,
and scaling error < 2e-5. These apply to the stated beam-limit benchmarks, not
arbitrary geometry or mode families. The batch also fixes extremal face naming
on small SI parts by using actual mesh bounds instead of OCCT's padded bounds.

The embedded Qt/VTK acceptance now passes on Linux using a virtual X display
and software OpenGL, with actual native modal/buckling jobs. It exercises mode
selection, animation, probing, sections, model save/reopen, checked-archive
reopening and CSV/selected-mode VTU export. Invalidating a review also clears
its obsolete mode choices and archive text. This is separate from the native
analytical benchmarks and offscreen VTK checks. Windows desktop acceptance
below remains required before merging; SolidWorks/nTop qualification remains
separate.

Completion regression: **630 passed, 52 skipped**, with a complete JUnit report.
The full suite includes the native/Gmsh/offscreen-VTK checks and the isolated Qt
desktop acceptance. On Linux, `ANVIL_QT_TEST_DISPLAY` can give only the desktop
child a display while the parent stays headless. The skipped tests require
other solver/license runtimes or the separate Tk desktop. The 0.19.0 wheel also
passes source-byte, headless import and CLI-schema checks.

## Windows cold-start acceptance follow-up

The desktop test now waits for each worker's configured native limit plus
archive/event-delivery grace, rather than imposing a 20-second import deadline
on a job allowed 120 seconds. A true timeout reports the workflow stage, busy
state, native limit, status text, captured errors and archive root. The entire
desktop subprocess retains a 900-second cap and must write a completion marker
after the entire workflow returns. Separate regressions distinguish
an import completing after 20 seconds from a genuine timeout or worker error.
Follow-up validation: both embedded desktop checks and all three waiter
regressions passed. The full real desktop workflow also passed with an injected
25-second surface-import startup delay. Windows confirmation remains pending.

## Windows acceptance before merging

Close ANVIL and run in PowerShell:

```powershell
cd C:\src\Anvil
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-019-modal-buckling
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-019-modal-buckling
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh,thermal,workbench3d,interchange,solidworks]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
& .\scripts\Install-CalculiX.ps1
if ($LASTEXITCODE -ne 0) { throw "CalculiX setup failed." }
$env:ANVIL_GMSH_TEST = "1"
$env:ANVIL_VIEWER_TEST = "1"
$env:ANVIL_QT_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest -ra
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m anvil acceptance-eigen --require-native --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Eigen acceptance failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m anvil solid-gui
```

Open `examples\modal-solid.json`, solve, switch modes, adjust amplitude,
animate/pause, section and export. Open `examples\buckling-solid.json`, solve,
inspect signed factors and reference loads. Edit density/material and confirm
review clears. Save/reopen model and checked run. Examples are small workflow
demonstrations; analytical qualification uses `acceptance-eigen`.

## CLI

```powershell
& .\.venv\Scripts\python.exe -m anvil schema solid-eigen
& .\.venv\Scripts\python.exe -m anvil solve-eigen .\examples\modal-solid.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil solve-eigen .\examples\buckling-solid.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil export-eigen-input .\examples\modal-solid.json --output .\runs
& .\.venv\Scripts\python.exe -m anvil inspect-eigen-run "C:\path\to\eigen-run"
& .\.venv\Scripts\python.exe -m anvil export-eigen-csv "C:\path\to\eigen-run" --output .\exports
& .\.venv\Scripts\python.exe -m anvil export-eigen-vtu "C:\path\to\eigen-run" --mode 2 --output .\exports\mode-02.vtu
```
