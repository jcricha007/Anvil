# ANVIL 004 — Convergence studies for imported mesh projects

ANVIL 0.4 extends the 002 study workflow to the named-region mesh projects from
003. It adds original conforming uniform refinement and project study services;
SolidsPy remains the only implemented FE backend. Existing case/result, plate
study, mesh and mesh-project schema 1.0 documents remain compatible. Project
study requests/reports and refinement maps are separate schema 1.0 documents.

## Refinement and physical semantics

Each parent triangle `(a,b,c)` receives one midpoint on each edge: `ab`, `bc`,
and `ca`. Its four children are `(a,ab,ca)`, `(ab,b,bc)`, `(ca,bc,c)`, and
`(ab,bc,ca)`. A global edge-to-midpoint table makes adjacent triangles share
exactly one midpoint. Children preserve the parent's counterclockwise orientation,
have one quarter of its area, and cover the same straight-sided geometry.
Triangle angles are unchanged: refinement does not repair a poor initial mesh
or recover curved CAD geometry that the imported mesh did not represent.

Old node indices remain unchanged. New nodes follow in sorted parent-edge order.
Parent element i produces elements `4*i` through `4*i+3`. With N vertices, E
unique edges and T triangles, the next mesh has `N+E` vertices, `4*T` triangles
and `2*E+3*T` edges. The next counts are checked before child allocation against
the 20,000-node / 40,000-triangle budget. These limits can stop a study before
the requested tolerance is met.

| Assignment / region | Refinement behavior |
| --- | --- |
| Named boundary-edge region | Split every parent edge into its two child edges; preserve names and segment direction. |
| Edge support | Constrain original and newly inserted nodes on that edge to the same zero DOFs. |
| Edge total force | Reintegrate the unchanged total force over the same physical region length. |
| Edge vector traction | Reintegrate the same Pa vector and thickness over child edges. |
| Node region | Retain exactly the original nodes; do not infer an edge or add midpoints. |
| Force per node | Retain the same forces at the same physical points; no multiplication by new mesh nodes. |
| Discrete node support | Retain the same supported points. Use an edge region when a continuous supported boundary is intended. |
| Element region | Include all four descendants of each member triangle. |
| Material / thickness | Remain fixed for every level. |

For an edge carrying constant line force q, its original equivalent force is
`q*L/2` at each endpoint. After splitting, its endpoints receive `q*L/4` each
and the midpoint receives `q*L/2`. Total force and moment are unchanged. This is
load reintegration from named assignments rather than reusing the coarse nodal
force vector. Overlapping loads continue to accumulate.

Derived nodes and elements do not have source Gmsh tags. Derived meshes therefore
clear their direct `source`, `source_node_ids`, and `source_triangle_ids` fields.
The full study retains the original project and raw source hash. Each refinement
map records parent/child mesh hashes and midpoint parent edges; it never invents
Gmsh IDs. `refine_project` returns both the new project and this map. Callers
using that API independently must retain the parent project and map if lineage
is needed.

## Study response and stopping

A `ProjectStudyRequest` embeds the starting project, selected response, tolerance,
maximum levels and a fixed support-band distance in metres. Supported responses
are maximum displacement magnitude, maximum absolute ux or uy, strain energy,
and signed mean ux or uy on a named boundary-edge region.

The region mean is `sum(L_e * (u_i+u_j)/2) / sum(L_e)`. It is a length-weighted
mean of the piecewise-linear displacement field, not a plain average over nodes.
For a uniformly loaded edge and a single force component this is work-conjugate
to the total force. The region name and component are stored in the request and
identified in the desktop/history view. Selecting an unloaded region is allowed;
it is a geometric response measurement, not automatically a work measure.

Level 1 is the supplied mesh. Each next level refines all triangles once. As in
002, relative change is `abs(q_new-q_old)/max(abs(q_new),abs(q_old))`, or zero
when both values are zero. At least three solves precede acceptance.
`tolerance_met` is a successive-response criterion, not an error estimate or
stress certification. `level_limit`, `mesh_limit` and `cancelled` report why the
study stopped without that claim. Cancellation waits for the current solve.
Raw and outside-support-band stresses are tracked separately; point loads,
point supports and reentrant corners can remain mesh-sensitive even when the
monitored displacement or energy changes little.

## Supplied acceptance cases

The exact imported tension patch has 1,000 N total force and 2 MPa axial stress.
Its three levels contain 4, 16 and 64 triangles; the signed mean end ux remains
`1.42857142857e-5 m`. The analytic stress/displacement field and
`U = 0.5 * F * mean(ux) = 0.00714285714286 J` are checked at each level.

The L bracket demonstration uses a -100 N total y force on `loaded-end`:

| Level | Nodes | Triangles | Mean end uy [mm] | Response change | Raw peak VM [MPa] |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 133 | 216 | -0.0046873951 | — | 1.699409 |
| 2 | 481 | 864 | -0.0050624087 | 7.408% | 2.444023 |
| 3 | 1,825 | 3,456 | -0.0052255762 | 3.122% | 3.387806 |
| 4 | 7,105 | 13,824 | -0.0052951657 | 1.314% | 4.641856 |

The supplied request uses a 1% tolerance and four levels, so it stops with
**level_limit**, not tolerance_met. With more levels requested, the next mesh
would exceed the resource budget and produce **mesh_limit** after level 4.
The increasing raw peak demonstrates why a displacement history must not be
presented as converged stress. The support-band filter does not remove the
reentrant corner and does not make that stress a design allowable.

## Desktop acceptance

1. In **Mesh project → Import**, open `examples/tension-mesh-project.json`, then
   **Build analysis case**. The mesh study button is now enabled for that project.
2. In **Mesh study**, choose **Region mean ux**, monitor **right**, tolerance 1%,
   and maximum levels 3. Run the study and inspect all three rows/history plots.
3. The original case remains selected after the study. **Load finest completed
   result** loads the final case/result and updates the mesh project builder to
   that final project's regions. The study retains its original starting recipe.
4. **Export run** saves the current solved project. **Export full study** saves
   every completed project/case/result and the refinement maps.
5. Repeat with `examples/l-bracket-mesh-project.json`, **Region mean uy**, monitor
   **loaded-end**, and four levels. Expect the values and level-limit stop above.
6. Edit case JSON or import/preview another mesh while a study runs. The older
   job's final result must be discarded. Plain case JSON still has no inferred
   refinement recipe. Generate a plate or build a named-region project first.

Builder edits apply on Build. A study uses the compiled project snapshot, not
unapplied form changes. A newly requested study after loading the finest level
starts from that finer project and may reach the mesh limit quickly.

## CLI and host integration

```powershell
python -m anvil converge-project .\examples\tension-project-study.json --output .\runs
python -m anvil converge-project .\examples\l-bracket-project-study.json --output .\runs
python -m anvil schema project-study
```

Both requests embed their starting mesh projects and are directly usable; no
other example file lookup is required by the CLI. A successful bounded study
returns exit code 0 even when its stop reason is level_limit or mesh_limit;
inspect the explicit stop reason and final response change. Invalid input or a
backend failure returns 2. Text/JSON uses UTF-8.

```python
from anvil import ProjectStudyRequest, run_project_study
from anvil.regions import read_mesh_project
from anvil.io import export_project_study

request = ProjectStudyRequest(
    project=read_mesh_project("part-project.json"),
    metric="region_mean_uy_m", monitor_edge_region="loaded-end",
    tolerance_relative=0.01, max_levels=4,
)
run = run_project_study(request)
folder = export_project_study(run, "runs")
```

Archives contain `project-study.json`, `base-project.json`, `study.csv`,
`levels.json`, complete per-level run folders with `mesh-project.json`,
`refinements/level-NNN.json`, and a recursive SHA-256 manifest. Export validates
the recipe, reconstructed refinement chain, compiled case digests, row values,
case/result association and array lengths before creating a directory. A
cancelled study with zero levels still retains its original project and request.

## Validation scope

Tests check child geometry/area, shared midpoints, region membership, lineage,
force and moment preservation with combined tractions/total forces/point forces,
continuous versus discrete supports, exact tension on all levels, nested-space
cantilever energy growth, and external-work equality. They cover response
metrics, zero loads, cancellation and snapshot isolation, preallocation budgets,
actual mesh-limit stopping, archives/mutation rejection, CLI and history plots.
Existing independent textbook CST comparisons remain in the suite. Withdrawn-Tk
checks cover imported-study completion, finest selection, both exports and edit
invalidation; they skip without a desktop display. Windows acceptance remains
required before merging. No automatic CI trigger or additional solver dependency
is introduced.
