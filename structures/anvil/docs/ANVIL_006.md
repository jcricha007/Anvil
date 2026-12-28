# ANVIL 006 — MYSTRAN membrane input bridge

Version 0.6.0 adds an original, headless deck writer for ANVIL's existing
`linear_static_plane_stress` case contract. Case/result schema 1.0 is unchanged.
The desktop, CLI and future Oxcart hosts call the same exporter. No aircraft
application or native MYSTRAN installation is required.

**This increment exports input only.** It does not execute MYSTRAN, parse native
results, register a second solve backend, or add shell bending/3D capabilities.
SolidsPy 1.1.0.post1 remains the working solve backend. An input export cannot be
opened with `inspect-run` as though it contained a solved result.

## Model mapping

| ANVIL input | MYSTRAN deck |
| --- | --- |
| Analysis | `SOL 1`, one static subcase; SI m, N, Pa |
| Node index i and XY coordinates | `GRID` i+1, basic coordinate frame, z=0 |
| Counterclockwise triangle index j | `CTRIA3` j+1, connectivity mapped to grid IDs |
| Uniform thickness | `PSHELL` 1: MID1=1, thickness in metres, MID2/MID3 blank (membrane only) |
| Isotropic E and nu | `MAT1` 1; G blank to derive E/[2(1+nu)] |
| Zero ux/uy supports | `SPC` set 1, components 1/2, union of repeated constraints |
| Out-of-plane and rotational DOFs | Components 3/4/5/6 fixed at every grid |
| Nodal forces | `FORCE` load set 2, basic frame, signed amplitude with a unit X or Y direction |

Duplicate loads at a node are consolidated with `math.fsum` before decimal
formatting; loads at supports are retained. All-zero resultant nodal loading
omits the LOAD selection and FORCE cards; the manifest explicitly flags native
zero-load acceptance as unverified. No gravity, mass, prescribed nonzero
motion, multi-material assignment, offset, pressure card or coordinate transform
is inferred. Negative Poisson ratios remain permitted by the ANVIL contract;
upstream MYSTRAN MAT1 may warn about them.

The writer uses paired 80-column large-field cards: card name in columns 1–8,
four 16-character fields per line, and matching explicit continuation labels.
Payload text is deterministic ASCII with LF line endings on Windows and POSIX.
User names remain in UTF-8 source JSON, rather than being interpolated into cards.

Each formatted numeric value must round-trip within 1e-9 relative error. Each
triangle's edge vectors and area must change by no more than 1e-8 relative to
its original geometry. Rounded material bounds and support rank are revalidated.
Precision loss, nonfinite implied G and load accumulation overflow are rejected
before creating the output directory. Small elements far from the origin may
need translation closer to the origin before export; no hidden translation is
performed. These thresholds are input-format checks, not solution error bounds.

## Public API and files

```python
from anvil import render_mystran_deck, export_mystran
from anvil.io import read_case

case = read_case("examples/tension.json")
text = render_mystran_deck(case)  # no files or native process
folder = export_mystran(case, "runs")
```

Every export creates `runs/mystran-<UTC>-<unique-id>/` containing:

- `model.bdf`: input deck; not an analysis result.
- `case.json`: exact validated source case.
- `id-map.json`: explicit node/element maps and property/material/SPC/LOAD IDs.
- `mesh-project.json`: optional original project, included only after recompiling
  it and verifying that its case digest matches the exported case.
- `manifest.json`: `kind=mystran_input_export`, `status=export_only`,
  `native_solver_executed=false`, application version, source case digest,
  target upstream commit, precision audit, warnings and payload file hashes.

The project retains named regions, assignments and imported mesh source IDs;
the deck uses ANVIL case indices +1. Neither prior export folders nor active
analysis results are overwritten.

In the desktop, generate/open a case or build a mesh project, then select
**Export MYSTRAN input** and choose a parent folder. Solving first is unnecessary.
The exporter reads the current validated case, reports errors and refuses to
export while a solve/study is running. Opening or generating a replacement case
clears the previous result, study and project linkage. The desktop's Case JSON
and Integrations tabs have been removed; JSON file interchange and the CLI
inventory remain available. `anvil integrations` labels MYSTRAN as `export_only`;
its native-backend `available` flag remains false.

## Primary upstream references

Writer target: [MYSTRANSolver commit
3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f](https://github.com/MystranSolver/MYSTRANSolver/tree/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f).
These sources were read to verify the format and field meanings:

- [Official SOL 1 CTRIA3/PSHELL statics example](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Build_Test_Cases/statics/ctria3_pshell_center.bdf)
- [Large-field reader FFIELD2](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A/FFIELD2.f90)
- [CTRIA3 processor](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_CTRIA.f90)
- [PSHELL processor, including blank MID2/MID3 semantics](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_PSHEL.f90)
- [MAT1 processor](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_MAT1.f90),
  [SPC processor](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_SPC.f90),
  [FORCE processor](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_FORMOM.f90)

No upstream source or executable was copied into ANVIL. A target source commit
is not a certified native binary version.

## Validation and remaining work

The 006 test module checks IDs, material/thickness, membrane-only properties,
all support components, duplicate/cancelling loads, support loads, zero loading,
ASCII safety, precision rejection, source project matching, checksums, unique
folders and both CLI paths. Independent textbook CST stiffness matrices are
assembled from the serialized cards for tension and cantilever examples, then
compared with SolidsPy displacement, constrained reactions and strain energy.
This verifies the exported physical input model under CST mathematics; it does
**not** establish MYSTRAN CTRIA3 formulation equivalence or native acceptance.

The full suite passed locally: **204 passed, 11 skipped** on headless Linux.
The skipped tests need a Tk display, including the new desktop export test.
Separately, pyNastran 1.4.1 in an isolated development environment parsed and
cross-referenced the supplied tension and L-bracket decks. pyNastran is not a
runtime/test dependency or an integrated solver. A reader check is not a native
MYSTRAN solve. No native MYSTRAN execution was available in this environment.

The next native-backend increment must discover an explicitly selected supported
binary, run it in an isolated directory with a timeout and captured diagnostics,
validate exit status and complete outputs, map parsed results through the saved
IDs, and pass actual tension/patch, cantilever, reaction, energy and equilibrium
benchmarks. Check element behavior independently before enabling `--backend
mystran`. New beams/shells/3D solids will require separate input/result contracts
and their own physical benchmarks.

## Windows acceptance

From the repository root in PowerShell:

```powershell
cd C:\src\Anvil
git fetch origin
git switch agent/anvil-006-mystran-export
git pull --ff-only origin agent/anvil-006-mystran-export
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
& .\.venv\Scripts\python.exe -m anvil export-mystran .\examples\tension.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Case export failed." }
& .\.venv\Scripts\python.exe -m anvil export-mystran-project .\examples\l-bracket-mesh-project.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Project export failed." }
& .\.venv\Scripts\python.exe -m anvil
```

Expected: the two CLI exports report `export_only` and
`native_solver_executed: false`; each printed folder contains the deck, source,
ID map and manifest. The project export also contains its source project.
In the GUI, export a generated case without solving, then open/build the supplied
L-bracket project and export again. Solve with SolidsPy and confirm ordinary
result display, run export and reopening still work. No MYSTRAN installation is
required for this PR's acceptance. Leave native acceptance pending explicitly.
