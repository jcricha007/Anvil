# ANVIL 011 — component contours and element probes

Version 0.11.0 adds postprocessing to the existing SolidsPy/MYSTRAN result
contract. No solver, element formulation, native recovery format, dependency,
input tab, case/result schema or study schema changes are introduced.

## Display and values

| Field | Stored component | Display conversion |
| --- | --- | --- |
| Stress XX / YY | σxx / σyy in global XY | Pa divided by 1e6 → MPa |
| Shear stress XY | τxy in global XY | Pa divided by 1e6 → MPa |
| Strain XX / YY | εxx / εyy in global XY | Dimensionless multiplied by 1e6 → microstrain |
| Engineering shear strain XY | γxy = 2 εxy | Dimensionless multiplied by 1e6 → microstrain |

All six contours use flat, unsmoothed element values and a signed diverging
color scale with symmetric limits. A small positive display floor keeps an
all-zero field's color range finite. Values are not clamped, averaged across
neighbors, reconstructed or changed by the color scale. Native text rounding
remains visible; a small nonzero component can be numerical output precision.
The support-band filter remains specific to the existing outside-band von Mises
view. Component contours and probe values are raw, unfiltered fields.

Probe elements is enabled by default. Click a solved triangle to highlight it
and open the Element probe output panel. It shows zero-based ANVIL element/node
IDs, actual solver/version, reference centroid/area, global stress/strain,
engineering shear, von Mises and nodal displacement. These IDs are case-list
positions, not original Gmsh IDs or one-based MYSTRAN deck IDs. Use an exported
native ID map when comparing external records.

The hit test uses the displayed mesh, including the deformation magnification.
Probe geometry is still reported in reference coordinates. Shared-edge or
exaggerated-deformation overlap ties choose the lowest case element ID;
collapsed displayed triangles are skipped. No nearest-element guess is made for
an outside point. Probing pauses for pan/zoom, busy jobs, history plots, disabled
probing and nonmesh/colorbar clicks. A new case/result job clears old selection.
Changing the field or scale retains the selected element ID and moves its
outline with the view. Clear probe removes the outline.

## Solver-free host API and CLI

```python
from anvil import probe_element, locate_element, read_run

loaded = read_run(run_directory)
value = probe_element(loaded.case, loaded.result, element_id=0)
print(value.stress_xx_pa, value.engineering_shear_xy)

selected = locate_element(loaded.case, (x_m, y_m), result=loaded.result,
                          deformation_scale=display_scale)
```

`ElementProbe` is a separate schema 1.0 SI record. Inspection validates mutable
case/result data, digest association and array lengths before reading fields.
`locate_element` returns `None` outside the displayed mesh. Importing the core
inspection API does not import Tk, Matplotlib or an optional solver.

```powershell
& .\.venv\Scripts\python.exe -m anvil probe-run "EXPORTED-RUN-DIRECTORY" --element 0
```

The CLI verifies the saved-run manifest, then prints the probe as SI JSON. It
never solves, downloads or launches a native executable. It supports existing
single-run archives and individual level runs from study archives. Invalid IDs,
nonfinite mutable data, mismatched cases and unverified archives are rejected.

## Validation and Windows acceptance

Tests cover exact axial tension/Poisson strain and pure shear (including the
engineering-shear factor), all six flat contour arrays and display conversions,
signed/zero color scales, reference/deformed/shared-edge/outside selection,
reflected/collapsed display geometry, invalid input and mutable-data rejection.
A synthetic native archive test forbids solver/process calls during CLI probing.
Two additional Tk workflows exercise component selection, probing, highlighting,
clear/stale state, colorbar clicks, pan/zoom and busy/disabled guards.
Local validation: **325 passed, 31 skipped**, and `compileall` passed. Skips
are 16 Tk workflows and 15 existing native tests. No native execution/recovery
logic changes. Headless stress and engineering-shear contour renders were
visually inspected; Tk skips do not establish
Windows GUI acceptance. Native physics and schemas are unchanged.

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-011-component-inspection
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-011-component-inspection
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain diagnostics." }

& .\.venv\Scripts\python.exe -m pytest .\tests\test_inspection.py -ra
if ($LASTEXITCODE -ne 0) { throw "Inspection checks failed." }

& .\.venv\Scripts\python.exe -m anvil
```

Require **21 passed**, no skips, from the inspection suite. In the desktop solve
with either backend, select all six new component fields, then click a triangle.
Confirm its orange outline, actual solver/version and raw component values in
Element probe. Change deformation scale to 100 and confirm selection follows the
displayed mesh. Test Clear probe, pan/zoom, and a newly generated case. Export run,
reopen it and repeat probing without solving again. No new native acceptance
suite is added because no native execution or recovery logic changes.

Optional native CLI archive check after setting the executable variable:

```powershell
$solveOutput = & .\.venv\Scripts\python.exe -m anvil solve .\examples\tension.json --backend mystran --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Native tension solve failed." }
$run = (($solveOutput -join [Environment]::NewLine) | ConvertFrom-Json).run_directory
& .\.venv\Scripts\python.exe -m anvil probe-run $run --element 0
if ($LASTEXITCODE -ne 0) { throw "Saved-run probe failed." }
```

See [BUILD_PATHWAY.md](BUILD_PATHWAY.md) for implemented repositories, planned
integrations, code boundaries and the next structural/thermal/coupling milestones.
