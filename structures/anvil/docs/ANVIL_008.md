# ANVIL 008 — native element validation and desktop review

Version 0.8.0 extends the optional MYSTRAN 19.0.0 native acceptance path to
TRI3 membrane stress and strain. A fully passing check produces an experimental
native run that **Open run** can display using the existing contours and reports.
Case/result schema 1.0 is unchanged. No additional dependency or native binary is
bundled. SolidsPy remains the registered solve backend; this increment does not
add a backend selector or reinstate the removed desktop tabs.

007's native tension and L-bracket nodal CLI comparisons passed on the user's
Windows machine on 2026-10-17. This is evidence for those nodal cases, not for
the new element parser. **008 native element acceptance remains pending.**

## Use and artifacts

```text
python -m anvil check-mystran examples/tension.json --elements --output runs
python -m anvil check-mystran-project examples/l-bracket-mesh-project.json --elements --output runs
```

The explicit executable/environment variable, version probe, process isolation,
time/file limits and retained diagnostics follow [007](ANVIL_007.md). Omitting
`--elements` retains the nodal-only path and status. The Python API equivalent is
`check_mystran(case, root, executable=..., include_elements=True)`.

Element mode adds:

- `native-elements.json`: original paired local fiber records, transformed global
  XY stress/strain, recomputed von Mises and integrated strain energy.
- `element_checks` and `element_tolerance_relative` in `native-check.json`.
- `review_run_directory` only when **all nodal and element checks pass**. The
  directory contains an ordinary case/result/summary/CSV/checksum run, with
  backend `mystran-experimental` and version 19.0.0. Optional matching project
  data are preserved. Result fields come from native output, not the reference.

The CLI prints the absolute review-run directory and exits 0 with
`element_check_passed`. Numerical disagreement exits 2 with `comparison_failed`;
malformed output raises a diagnostic error and leaves a failed report. Failed
checks never create a review run. SolidsPy's separately named reference result
is retained in the parent check folder.

Open the printed **review_run_directory** in ANVIL's **Open run** dialog to see
native contours. The enclosing check root is a diagnostic archive, not a single
run. Keep the full check folder to retain raw F06, executable identity, reference
and check metrics alongside the portable review run. Ordinary **Solve** still
uses SolidsPy and does not launch MYSTRAN.

## Verified native conventions

The deck explicitly requests `STRESS(PRINT,PUNCH,VONMISES) = ALL` and
`STRAIN(PRINT,FIBER,VONMISES) = ALL`. The FIBER descriptor matters: upstream's
default strain output is STRCUR, which mixes membrane and curvature rows rather
than two physical faces. The reader rejects that default format instead of
interpreting a curvature row as a second surface strain.

The strict F06 reader requires:

- Completed report, real static subcase 1, local-element frame and TRI3 type.
- Explicit fiber, Normal-X/Normal-Y/Shear-XY and von Mises column headers.
- Each exported element ID exactly once in each stress and strain table.
- An `Anywhere` first fiber row of 149 columns followed immediately by an
  `in elem` second row of 123 columns. The first four values use ES13.5, the
  principal angle uses F9.3, and remaining scalar values use ES13.5.
- Finite fields, complete continuations and supported IDs. Duplicate/missing
  tables, elements, other frames/types/subcases, bad widths and nonfinite values
  are rejected.

Raw row values are fiber distance, xx, yy, xy, principal angle, major, minor,
von Mises, then transverse xz/yz on the first row. For strain, xy is engineering
shear gamma, not tensor epsilon_xy. Principal angles and principal/strain-von-Mises
columns are retained as raw diagnostics, but are not exported as certified
principal results. The native stress von Mises column is checked against the
stress components; displayed von Mises is recomputed from the global tensor.

For each counterclockwise input triangle, local x follows node 1 to node 2,
local z is +Z, and local y completes the orthonormal frame. With c/s the first
edge direction, Q has columns `(c,s)` and `(-s,c)`. Stress transforms as
`S_xy = Q S_local Q^T`. Strain transforms the tensor with off-diagonal gamma/2,
then converts the global off-diagonal back to engineering gamma. The fiber
pairs must describe ±thickness/2 and agree within tolerance before their mean
can represent ANVIL's membrane field. Transverse fields must be zero within the
stated field scale. This does not add plate bending or shells to the input model.

## Mathematical acceptance

Nodal checks retain the 007 tolerance of 1e-5. Element text has six significant
figures, so the element comparison tolerance is **5e-5**, applied to finite,
explicitly normalized metrics:

- Maximum global stress/strain difference from the validated SolidsPy reference,
  normalized by the maximum absolute reference field across the mesh.
- Constitutive consistency with isotropic plane-stress D and engineering shear.
- Strain consistency with textbook CST `B u` evaluated from native displacement.
- Agreement of face pairs, zero transverse fields, physical fiber distances and
  consistency of native stress von Mises with its components.
- Internal nodal force from `sum(t A B^T sigma)`, free-DOF residual and supported
  reaction balance, normalized by the sum of input nodal force norms.
- Integrated energy `0.5 * sum(t A sigma:epsilon)` against both the reference
  strain energy and `0.5 * sum(F dot u)` from native displacement.

These are global field-scale checks, not per-component relative error bounds.
Rotating rounded local components can yield small nonzero global components
where the exact solution is zero; those values are preserved, not clamped.
The result's reactions are zero on free DOFs as required by the shared contract;
raw native SPC values remain in the nodal artifact and are checked first.
The printed native field precision is different from SolidsPy's floating-point
residual acceptance. Neither tolerance establishes discretization error, mesh
convergence, design allowables, small-displacement validity or general native
element equivalence.

The postprocessor forms no stiffness solve. Native displacement, reaction,
stress and strain remain native data. The independent B/D calculations check
those data; they never replace native fields or conceal a failed comparison.

## Validation status and native gate

Local headless validation: **268 passed, 18 skipped**. The skips comprise
11 desktop tests, 3 existing native nodal tests and 4 new native element tests.
Synthetic source-format tests cover table structure, tensor rotations, cyclic
node ordering, engineering shear, invalid fields/physics, failed-report status,
and gated run export/reopening. A pure-shear benchmark independently integrates
constant boundary traction, and its affine solution is checked locally with
SolidsPy. No synthetic process test is reported as a native MYSTRAN solve.

The four actual native element tests cover:

1. Exact tension/Poisson strain with cyclic connectivity that changes local axes.
2. Exact pure shear with engineering gamma and consistent full-boundary tractions.
3. Cantilever stress/strain, internal force and energy recovery.
4. Imported L-bracket fields and a reopenable run retaining its mesh project.

These tests run only when `ANVIL_MYSTRAN_EXECUTABLE` is set and never substitute a
mock process for the native executable. All four must pass on Windows before
backend activation proceeds. SolidsPy remains needed as the acceptance reference.

## Primary implementation references

All references are pinned to the [MYSTRAN 19.0.0 tag](https://github.com/MystranSolver/MYSTRANSolver/tree/19.0.0),
source commit `3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f`:

- [Stress table headers and WRITE_OES_CTRIA3 1703/1704 formats](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/WRITE_ELEM_STRESSES.f90)
- [Strain table headers and WRITE_OST_CTRIA3](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/WRITE_ELEM_STRAINS.f90)
- [Shell stress fields and fiber distances](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L92/SHELL_STRESS_OUTPUTS.f90)
- [Shell strain FIBER versus STRCUR assembly](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L92/SHELL_STRAIN_OUTPUTS.f90)
- [Engineering-shear principal strain convention](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK9/L91/PRINCIPAL_STRAIN_2D.f90)
- [First-edge local axes](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/EMG/EMG1/ELMGM1.f90)
- [Allowed case-control descriptors](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/LK1/L1A-CC/CHK_CC_CMD_DESCRIBERS.f90)
- [Element output names](https://github.com/MystranSolver/MYSTRANSolver/blob/19.0.0/Source/Modules/MODEL_STUF.f03)

No upstream source was vendored.

## Windows acceptance

Reuse the executable installed and hash-checked for 007:

```powershell
cd C:\src\Anvil
git fetch origin
git switch agent/anvil-008-native-elements
git pull --ff-only origin agent/anvil-008-native-elements
if ($LASTEXITCODE -ne 0) { throw "Update failed." }
cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }
if (-not $env:ANVIL_MYSTRAN_EXECUTABLE) {
    $env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
}
if (-not (Test-Path $env:ANVIL_MYSTRAN_EXECUTABLE)) { throw "MYSTRAN executable is missing; use the ANVIL 007 installation steps." }
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain any native diagnostic folders." }
& .\.venv\Scripts\python.exe -m pytest .\tests\test_mystran_element_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native element acceptance failed." }
& .\.venv\Scripts\python.exe -m anvil check-mystran .\examples\tension.json --elements --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Tension element check failed." }
& .\.venv\Scripts\python.exe -m anvil check-mystran-project .\examples\l-bracket-mesh-project.json --elements --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Project element check failed." }
& .\.venv\Scripts\python.exe -m anvil
```

Expected: **4 passed** in the dedicated native element suite, then both CLI
commands report `element_check_passed` and a review-run directory. In the desktop,
choose **Open run** and select a printed **review_run_directory**. Check native
von Mises/displacement contours and the experimental backend identity in the
opened-run status. The desktop still has only the three input tabs. Preserve the
full check directory if any native output format or physical check fails.
