# ANVIL 003 — Imported meshes and named boundary conditions

ANVIL 0.3 adds an original Gmsh reader, portable mesh projects, named regions,
and a desktop project editor. The same SolidsPy plane stress solver and
case/result schema 1.0 remain in use. The importer, compiler, and persistence
functions work without Tk, Matplotlib, or a running Gmsh installation.

## Import contract

The first supported exchange format is **Gmsh MSH 2.2 ASCII**, following the
[official legacy format specification](https://gmsh.info/doc/texinfo/#MSH-file-format-version-2).
In Gmsh, set `Mesh.MshFileVersion = 2.2; Mesh.Binary = 0;` before saving.
Export linear triangles and their physical boundary groups. Coordinates must
lie in a constant-z plane parallel to XY. ANVIL records that z offset and solves
in XY; tilted/warped surfaces require an explicit coordinate transformation
outside this release.

Source coordinate units are required: `m`, `mm`, `cm`, or `in`. All imported
coordinates, selections, thicknesses, and saved JSON then use SI. Units are
never inferred from mesh dimensions. Material modulus and traction use Pa;
force uses N. A saved ANVIL SI mesh is not rescaled when reopened.

Supported element types are TRI3 (type 2), boundary LINE2 (type 1), and POINT1
(type 15). Positive, sparse source tags are mapped to zero-based list indices.
Clockwise triangles are reversed and counted. Source filename, raw file SHA-256,
source units, z offset, node tags, and triangle tags remain in the mesh document.
Physical point, line, and surface groups become node, edge, and element regions.
An unnamed positive physical tag becomes `physical-<tag>` within its dimension.
Element regions are retained for selection/provenance; this release still has
one material and one thickness for the whole mesh.

The reader rejects binary/MSH 4.x files, unknown sections, quads, higher-order
and volume cells, invalid counts/tags, missing references, coincident or unused
nodes, duplicate/degenerate triangles, non-manifold edges, and named line groups
that contain interior edges. Export only the needed mesh sections, without
postprocessing fields. Geometry checks are not a general mesh-quality or
self-intersection certificate. Import is bounded to 32 MiB, 20,000 nodes,
40,000 triangles, and 120,000 total element records. Existing case limits apply.

## Mesh project and assignment semantics

`MeshDefinition` and `MeshProject` are separate strict schema 1.0 documents.
A mesh project embeds the SI mesh and a `RegionSetup`: material, thickness,
support assignments, and loads. It can be saved before supports have been
assigned. `build_region_case(project)` validates the complete setup and creates
an ordinary schema 1.0 `AnalysisCase`. Each connected component must restrain
its planar rigid-body modes; the solver additionally checks numerical stability.

Supports fix ux, uy, or both to zero on a node or boundary-edge region. Shared
supports combine their fixed DOFs. Loads use global X/Y vector components;
there is no implicit normal direction or pressure sign convention.

For a straight edge of length L and constant force per unit length q, the
consistent nodal forces are the integral of each linear shape function:

`f_i = integral(N_i * q ds) = q * L / 2` at each endpoint.

- **Edge total force [N]:** q = requested total vector / sum of region edge lengths.
- **Edge traction [Pa]:** q = traction vector * thickness in metres.
- **Nodal force [N/node]:** apply the specified vector to every region node.

Shared endpoints accumulate edge contributions. Overlapping load assignments
also accumulate, including at supported DOFs. The total-force option preserves
the requested force on nonuniform meshes; the traction option changes force
when thickness changes. These are distinct inputs. An edge-total-force over
several disconnected segments is distributed over their combined length.

Coordinate selection creates named node or boundary-edge regions using
`abs(coordinate - value) <= tolerance`, in metres. An edge is selected only if
both endpoints qualify. The selection must be nonempty, tolerance positive and
finite, and the name unused within that region kind. Stored memberships are
explicit mesh indices. There is no automatic remeshing or transfer of selections
to another imported mesh in 003.

## Desktop acceptance

1. Launch `python -m anvil`. In **Mesh project → Import**, click **Open mesh
   project** and open `examples/tension-mesh-project.json`. The preview replaces
   the current case and disables solving until a new case is built.
2. In **Regions**, select `right` and preview it. Check the highlighted two-edge
   boundary. The unequal edge lengths are 25 and 75 mm.
3. In **Conditions**, inspect the left ux support, anchor uy support, and
   1,000 N total force on the right. Click **Build analysis case**, then **Solve**.
   The maximum ux is 0.014285714 mm; element von Mises is 2 MPa.
4. Export a run. Its `mesh-project.json` retains the source metadata, groups,
   material and assignments alongside the ordinary case, result, summary, CSV,
   and checksum manifest. Reopen the project and rebuild to reproduce the case.
5. Open `examples/l-bracket-mesh-project.json`, build and solve. This exercises
   a nonrectangular mesh with 133 nodes and 216 triangles. Its reentrant corner
   can produce mesh-sensitive stresses; it is a demonstration, not a verified
   converged stress benchmark.
6. To start from a raw mesh, choose source units **mm** and import either example
   `.msh`. Assign supports and loads through **Conditions**. Use **Regions** to
   add coordinate selections, and save the project before closing.
7. Builder changes take effect when **Build analysis case** is clicked. The
   current case/result is a separate snapshot. Editing case JSON detaches that
   snapshot from the project and clears results. Importing or previewing a mesh
   during a background job discards the old job's eventual result. Generated
   plate mesh studies remain available only for a generated plate recipe.

## CLI and host API

```powershell
python -m anvil import-mesh .\examples\tension-regions-mm.msh --units mm --output .\runs\mesh.json
python -m anvil mesh-info .\runs\mesh.json
python -m anvil build-case .\examples\tension-mesh-project.json .\runs\imported-case.json
python -m anvil solve-project .\examples\tension-mesh-project.json --output .\runs
python -m anvil solve-project .\examples\l-bracket-mesh-project.json --output .\runs
python -m anvil schema mesh
python -m anvil schema project
```

Import/build output files refuse overwriting unless `--overwrite` is passed.
`solve-project` creates a unique run directory and includes the project. Import
and validation failures return exit code 2. All JSON files are UTF-8.

```python
from anvil import import_gmsh, MeshProject, RegionSetup, build_region_case, solve_case
from anvil.io import export_run

mesh = import_gmsh("part.msh", units="mm")
setup = RegionSetup(
    thickness_m=0.005,
    supports=[dict(name="Clamp", region_kind="edges", region="clamp")],
    edge_forces=[dict(name="End force", region="loaded-end", total_fy_n=-100)],
)
project = MeshProject(name="Part analysis", mesh=mesh, setup=setup)
case = build_region_case(project)
result = solve_case(case)
folder = export_run(case, result, "runs", mesh_project=project)
```

Exports recompile the provided project and compare its case digest to the solved
result before creating a directory. Changed assignments cannot be archived as
though they produced an older solution. The embedded mesh is sufficient to
rebuild without the original `.msh`; the raw source hash identifies that file
but does not recreate its exact bytes.

## Traditional FEM validation

The original tension fixture has L=0.5 m, h=0.1 m, t=0.005 m, E=70 GPa,
nu=0.33, and total Fx=1,000 N. The analytic plane stress solution is:

- sigma_x = F/(h*t) = 2 MPa; sigma_y = tau_xy = 0.
- ux = sigma_x*x/E; uy = -nu*sigma_x*y/E.
- ux at x=L = 1.42857142857e-5 m.
- U = F*ux(L)/2 = 0.00714285714286 J.

With right-edge lengths 0.025 and 0.075 m, q=10,000 N/m. The equivalent nodal
forces from bottom to top are 125, 500, and 375 N, summing to 1,000 N and a
moment about the origin of -50 N*m. Tests verify these hand integrals, reversed
edge orientation, traction equivalence, thickness behavior, force accumulation,
and the exact displacement/stress/energy field through the actual backend.

The existing independent textbook CST assembly and plate-study tests continue
to run. Additional tests exercise malformed imports, explicit unit conversion,
source tags/hashes, orientation repair, coordinate regions, stale-project export
rejection, CLI round trips, and headless region rendering. Desktop tests cover
forms, build/solve/export, JSON detachment, and import during a background job;
they skip if no Tk display is available. Run `python -m pytest` on Windows for
desktop acceptance. No automatic CI trigger or new solver dependency is added.
