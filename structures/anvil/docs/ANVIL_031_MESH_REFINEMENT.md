# ANVIL 031 — local box refinement and C3D10 mesh quality

In **Geometry and mesh**, select a box, its bulk mesh size, a face such as
`xmin`, the desired size at that face, and a transition depth. Click **Generate
volume mesh**, then **Inspect active mesh quality**. The inspector colors cells
by the selected metric. Selecting a table row highlights that element in the
reference mesh. CSV export includes all elements with zero-based indices and the
mesh digest. The table lists the lowest 25 values of the selected metric.

**Coverage.** Local refinement supports one of the six named planes of a
generated axis-aligned box. The Gmsh 4.15.2 background field increases linearly
with distance from that plane until it reaches the bulk size. These sizes are
targets. The report summarizes the actual surface facets and their median
areas. The first release accepts a fine size between one eighth of the bulk
size and the bulk size (exclusive at the upper bound). Transition depth spans
at least one fine size and fits inside the box. Estimated mesh cost and existing
30,000-node / 12,000-element limits apply.

Quality inspection also accepts existing valid C3D10 meshes, including imported
ones. Regeneration clears active assignments. Rebuild supports and loads on the
new mesh and save a new project. ANVIL 030 projects bind selections to their
original mesh digest. Arbitrary CAD-face transfer and automatic adaptive
refinement remain future work.

| Metric | Meaning |
| --- | --- |
| Corner mean ratio | Dimensionless corner tetrahedron shape, with 1 for an equilateral tetrahedron. It uses the six corner-edge lengths and absolute corner volume. |
| Minimum sampled normalized Jacobian | Minimum of det(J) divided by the product of its three column lengths, evaluated at four Gauss points, four vertices, six edge midpoints and the centroid. Sensitive to quadratic midside distortion and the reference coordinate directions. |
| Longest corner edge | Maximum corner-to-corner chord in metres. |
| Quadrature volume | Element volume in cubic metres from four integration points. |

The sampled Jacobian measures shape at the listed points. Neither a good shape
score nor a local size target establishes solution accuracy. Use a response
study appropriate to the part and its loading.

## Reproduce and inspect

```powershell
python -m anvil mesh-solid examples/refined-box.json --output runs
python -m anvil mesh-quality PATH_TO_MESH_DIRECTORY --csv quality.csv
python -m anvil.mesh_quality_ui PATH_TO_MESH_DIRECTORY
```

The refined mesh directory includes the recipe, Gmsh logs, converted C3D10
mesh, quality arrays, facet areas and inventory. Reopening recomputes the
metrics from the archived coordinates, verifies mesh and request identity,
and checks every named boundary against all six nodes of each face and the
analytical face area. For a standalone mesh JSON, `mesh-quality` computes
geometry diagnostics directly.

## Qualification

The native Windows gate runs all six face directions through Gmsh. It then
compares a uniform 120 × 40 × 40 mm bar to two meshes refined at opposite ends.
For each mesh it rebuilds named supports and loads, runs independent force and
mixed displacement/force cases with CalculiX 2.23, and replays their native
outputs. The reference is 1 µm extension, 1 MPa axial stress and 0.0008 J
strain energy. The mixed case has a 200 N applied force and a 1,400 N actuator
reaction. The allowed response error is 2 × 10⁻⁵ relative. On the selected end,
the benchmark requires median facet area below 65% of both the uniform and
opposite face values. On the far end it must exceed 65% of the uniform value.

Run `scripts/Test-MeshRefinement.ps1 -DesktopChecks -NativeChecks -Launch
-CalculiX C:\path\to\ccx_static.exe`. It opens the fresh refined mesh after
validation. Without native checks, launch uses the recorded Gmsh fixture.
