# ANVIL 012 — geometry recipes and direct Gmsh meshing

Version 0.12.0 adds an optional direct Gmsh 4.15.2 integration outside the original
spreadsheet. SolidsPy and MYSTRAN remain the two implemented spreadsheet solvers.
There is no new bending or 3D analysis contract in this increment.

## Behavior

- Versioned strict SI `GeometryRequest`: rectangular plate with a circular hole,
  or L-bracket with a circular inside fillet. The fillet fills the reentrant corner;
  its centre is `(leg_width + fillet_radius, leg_width + fillet_radius)`.
- Named boundaries: `left`, `loaded-end`, `bottom`, `top`, plus `hole` or
  `inner`/`fillet`; node group `anchor` at the origin and element group `body`.
- Desktop **Mesh project → Import → Generate geometry (Gmsh)** opens a recipe
  editor. Generate runs asynchronously; the old project remains until success.
  Review Conditions, then **Build analysis case**. The three main input tabs are
  unchanged. Open/save recipe retains material, thickness and saved assignments;
  selecting tension/cantilever replaces support/load assignments explicitly.
- Tension preset: left ux, origin uy, total end Fx. Cantilever: left ux/uy,
  total end Fy. Material and thickness remain editable in the mesh project.
- `mesh-geometry RECIPE --output runs --timeout 120` and `schema geometry` support
  headless use. `generate_geometry_mesh` is a UI-independent host-facing API.
- Native/API version checks, single-thread settings and disabled user config.
  No arbitrary Gmsh scripts are accepted. Default 120-second worker timeout,
  maximum 600 seconds, 32 MiB per output file and 128 MiB total output budget.
  Recipe dimensions are bounded to 1 µm–1 km, aspect ratio ≤100 and approximate
  area/target-size² ≤5000. Existing importer node/element limits remain enforced.
- Retained unique `gmsh-mesh-*` folders include source recipe, `.geo_unrolled`,
  raw mesh, project, logs, runtime versions, analytic/polygon area comparison and
  SHA-256 file inventory. Failures retain diagnostics and never fall back to
  another mesher or overwrite the old project.

Circle/fillet nodes are checked against the analytic radius; triangles approximate
curves with chords. The area check allows at most 1% difference from the analytic
shape; this is an integrity check, not a discretization accuracy certificate.
Uniform midpoint refinement preserves existing polygon edges. To refine curved
geometry, regenerate the recipe with a smaller target size. Study convergence on
one polygon does not certify curved-boundary or peak-stress convergence.

## Verification

Native Linux acceptance exercises each actual geometry through CLI generation,
physical groups, version/hash checks, named-load compilation, SolidsPy solve,
force/moment/free-DOF balance, `U = 1/2 uᵀf`, linear load scaling and archive reopen.
The bracket area is independently `w(L+H)-w²+r²(1-π/4)`; plate area is `LH-πr²`.
Contract/process tests cover invalid recipes, dependency preflight, timeout,
nonzero exit, output budget and retained diagnostic hashes.

Tk workflow tests cover asynchronous load and failure retention using a controlled
worker result. A graphical display and native Windows Gmsh/MYSTRAN are unavailable
in the development environment; Windows desktop and native runtime acceptance
remain pending. No new native MYSTRAN test pass is claimed in this PR.

## Windows checkout, install, test and launch

```powershell
cd C:\src\Anvil

git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed." }
git switch agent/anvil-012-geometry-meshing
if ($LASTEXITCODE -ne 0) { throw "Branch switch failed." }
git pull --ff-only origin agent/anvil-012-geometry-meshing
if ($LASTEXITCODE -ne 0) { throw "Update failed." }

cd structures\anvil
if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    py -3.12 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Environment creation failed." }
}
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solidspy,gui,gmsh]"
if ($LASTEXITCODE -ne 0) { throw "Installation failed." }

$env:ANVIL_MYSTRAN_EXECUTABLE = Join-Path $env:LOCALAPPDATA "Oxcart\runtimes\mystran\19.0.0\mystran.exe"
$env:ANVIL_GMSH_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { throw "Tests failed; retain diagnostics." }
& .\.venv\Scripts\python.exe -m pytest .\tests\test_gmsh_geometry_acceptance.py -ra
if ($LASTEXITCODE -ne 0) { throw "Native geometry acceptance failed; retain diagnostics." }

& .\.venv\Scripts\python.exe -m anvil mesh-geometry .\examples\plate-hole-geometry.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Plate-hole meshing failed." }
& .\.venv\Scripts\python.exe -m anvil mesh-geometry .\examples\filleted-l-bracket-geometry.json --output .\runs
if ($LASTEXITCODE -ne 0) { throw "Filleted bracket meshing failed." }
& .\.venv\Scripts\python.exe -m anvil
```

Optional macOS/Linux installation uses the same `[test,solidspy,gui,gmsh]` extras.
Gmsh's native wheel may require platform GL/X libraries; Linux acceptance here used
libXft from Ubuntu alongside the installed GL/GLU libraries. ANVIL does not install
OS libraries automatically. macOS native geometry acceptance remains pending.

## Desktop acceptance before merge

1. **Mesh project → Import → Generate geometry (Gmsh)**. Open
   `examples/plate-hole-geometry.json`; generate. Confirm a hole, named groups and
   tension assignments. **Build analysis case**, choose SolidsPy, solve and inspect
   stress components/element probes. Export and reopen the run.
2. Generate `examples/filleted-l-bracket-geometry.json`. Confirm the rounded inside
   corner, clamp and downward end force. Build and solve; inspect deformation.
   Repeat with MYSTRAN if configured, then export and reopen that result.
3. Save/reopen a recipe. Change target mesh size and regenerate; confirm the saved
   generation folder includes recipe, native mesh, project and meshing report.
4. Enter an invalid hole radius. Confirm validation and preservation of the prior
   mesh. The dialog must remain responsive while meshing.

[Build pathway and integration inventory](BUILD_PATHWAY.md) lists the next stages:
validated MYSTRAN beam/shell contracts, then Elmer thermal/structural, followed by
one-way load exchange and later preCICE coupling. The standalone and host-facing
service boundaries remain separate from the desktop.
