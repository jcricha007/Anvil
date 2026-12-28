# ANVIL 002 — Mesh studies and result interpretation

ANVIL 0.2 adds repeatable mesh studies, signed displacement components, and
spatially qualified stress reporting to the standalone workbench. It uses the
same pinned SolidsPy backend and preserves case/result schema 1.0. Existing 001
case JSON files still load, solve, and produce the same physical result.

## Mesh study contract

The study input is a separate schema 1.0 `StudyRequest` containing a generated
plate recipe, a monitored response, a relative tolerance, a maximum level
count, and a support exclusion distance. The supplied
`examples/cantilever-study.json` reproduces the case checked against conventional
FEM during 001 acceptance.

Every level doubles **both** division counts and rebuilds the end traction
loads from the unchanged total force. Material, dimensions, thickness, force,
and support preset remain identical. This is not a subdivision that leaves the
original coarse nodal forces behind. Arbitrary opened/edited case JSON has no
verified load-region recipe, so automatic refinement is not offered for it.
Single-case solving remains available for those meshes.

Supported monitoring quantities are signed, traction-weighted tip displacement
(y for cantilever, x for tension), maximum displacement magnitude, maximum
absolute ux or uy, and strain energy. The right edge's trapezoidal integration
weights define its mean displacement, including for a zero-force case. For
these plate presets, `U = 0.5 * total_force * tip_displacement` is an independent
work/energy check.

For consecutive values q(k-1) and q(k), the reported relative change is:

`abs(q(k) - q(k-1)) / max(abs(q(k)), abs(q(k-1)))`

It is zero when both values are exactly zero. At least three solved levels are
required before this change can satisfy the tolerance. `tolerance_met` only
means that this successive-mesh criterion was met; it is not an estimated
error bound, proof of asymptotic convergence, or stress certification.

Stop reasons are explicit:

| Reason | Meaning |
| --- | --- |
| `tolerance_met` | Selected response change meets tolerance after >=3 levels |
| `level_limit` | All requested levels completed without meeting tolerance |
| `mesh_limit` | Next level would exceed 20,000 nodes or 40,000 triangles |
| `cancelled` | Stop requested; completed solves retained |

The mesh budget is checked before case allocation. Cancellation is cooperative
at solve boundaries; an active in-process SolidsPy solve must finish first.
A backend failure raises an error rather than reporting successful convergence.
The optional progress callback receives a separate row snapshot and is never
called with live mutable GUI widgets.

## Default cantilever acceptance

L=0.5 m, h=0.1 m, t=0.005 m, E=70 GPa, nu=0.33, end force=-100 N.

| Divisions | Triangles | Max magnitude [mm] | Weighted end uy [mm] | Raw peak VM [MPa] |
| --- | ---: | ---: | ---: | ---: |
| 24 x 6 | 288 | 0.13284005 | -0.13139559 | 5.312727 |
| 48 x 12 | 1,152 | 0.14406762 | -0.14248931 | 6.204805 |
| 96 x 24 | 4,608 | 0.14727511 | -0.14564704 | 7.077553 |
| 192 x 48 | 18,432 | 0.14813562 | -0.14648762 | 8.168988 |

At 1% tip-displacement tolerance, the fourth level meets the response criterion
(~0.574% change), while the increasing support-region stress remains explicitly
qualified. The raw maximum is never relabeled a converged design stress.

The test suite also assembles a separate conventional CST reference with
`Ke = t*A*B.T*D*B`, area-coordinate shape derivatives, physical metre coordinates,
and a dense NumPy solve. It calls no SolidsPy element/assembly/recovery routines.
Displacements, element stresses, reactions, and three energy expressions are
compared against the production adapter for the screenshot case and another
geometry/material/load combination. The reference is test-only code.

## Stress interpretation

Every single-run `summary.json` reports signed ux/uy ranges, separate maximum
absolute ux/uy, maximum displacement magnitude with its node/location and
components, raw peak stress with its element/centroid, and a second maximum
outside a support band. Raw `result.json` fields are unchanged.

The support band uses a fixed physical distance in metres. Element centroids
are tested against all constrained nodes and boundary segments whose endpoints
share a constrained DOF. Interior constrained nodes remain point supports;
interior edges are not automatically treated as constrained lines. This test
does not identify every concentration or prove a mathematical singularity.

The reporting distance defaults to 0.01 m in the desktop and supplied study.
Standalone summaries/CLI solves with no explicit distance use 10% of the
smaller model span. The actual distance is always recorded. Zero disables
exclusion; if every centroid is excluded, outside-band stress is **unavailable**,
never silently zero. The filtered maximum is not a stress correction or an
allowable. The raw contour and peak marker remain available alongside a
separate, explicitly filtered contour.

Displacement X/Y views use signed values with a diverging color scale. The
magnitude view uses sqrt(ux^2+uy^2). Plot deformation scaling never changes
reported physical displacement, stress, energy, or exports.

## Desktop acceptance

1. Launch `python -m anvil` and solve the default plate. Inspect ux, uy, magnitude,
   raw stress peak location, and outside-band stress in **Current case results**.
2. Open **Mesh study**, keep 1% tolerance and four levels, then **Run mesh study**.
   The level table updates in the background, and the finished view separates
   response change from raw/filtered stress trends.
3. The current base case remains selected after a study. Click **Load finest
   completed result** to synchronize the case JSON, mesh, and result to that level.
   Plate builder fields remain a separate new-case builder, as in 001.
4. Use **Export full study** and inspect `study.json`, `study.csv`, `levels.json`,
   the per-level run folders, and the recursive checksum manifest. **Export run**
   saves only the current case/result with its summary and explicit band distance.
5. Edit the case JSON during a study. Old results/studies are cleared, a stop is
   requested, and the older job's eventual completion is discarded.
6. Generate a new plate before starting another study from different base mesh
   divisions. Opened JSON never has a guessed refinement recipe.

## Command line and host API

```powershell
python -m anvil converge .\examples\cantilever-study.json --output .\runs
python -m anvil solve .\examples\cantilever.json --support-band 0.02 --output .\runs
```

```python
from anvil import StudyRequest, run_mesh_study, summarize_result
from anvil.io import export_study

run = run_mesh_study(StudyRequest())
print(run.report.stop_reason)
folder = export_study(run, "runs")
```

Case/result schema 1.0 is retained. Study input/report and summary documents
have separate schema 1.0 contracts. Export rejects stale case/result pairs,
modified recipes, row/result mismatches, and mismatched level counts before
creating the study folder. Archives contain every completed case/result,
summary, CSV output, and per-level and recursive SHA-256 manifests.

All application JSON/CSV files use explicit UTF-8 encoding, including test
fixtures. CLI inputs with another encoding return an actionable error and exit
code 2. Regression coverage runs the CLI study/solve test under simulated UTF-8
and Windows CP1252 text defaults; it does not silently reinterpret non-UTF-8 files.

## Validation scope

Tests exercise physical convergence, constant-stress tension, energy and load
preservation, zero response, cancellation boundaries, level/mesh limits, request
snapshot isolation, stress-mask semantics, unavailable filtered stress, signed
contours, CLI execution, and archive provenance. Real withdrawn-Tk workflow tests
cover study completion, loading the finest result, both exports, and edit-during-run
invalidation. Those tests skip only when no Tk display is available; they should
run during Windows CLI verification. This milestone adds no new solver backend,
CAD import, 3D analysis, nonlinear physics, or CFD coupling.
