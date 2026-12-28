# Coreweave and Anvil studies

**Experimental linear screening.** Use explicit SI inputs. These are synthetic
verification examples. They establish no material qualification, airframe
strength, instability, damage tolerance or manufacturing release.

## Run a first study

Use a Python 3.12 environment with NumPy, SciPy, Pydantic 2, Anvil, Coreweave
and the repository's owned-process library available. For a source checkout
from the repository root in PowerShell, set the source paths and write new
demo files to a fresh directory.

```powershell
$env:PYTHONPATH = (Resolve-Path 'software/coreweave','software/skyfall','structures/anvil/src','software/owned-process/src').Path -join ';'
python structures/anvil/scripts/create_coreweave_examples.py demo
python -m oxcart_coreweave.geometry_workbench
```

Open project → baseline.cwgeom. Under **Panel analysis** choose **Solve
current snapshot**, select baseline.json, choose a new output directory
and confirm. This includes unsaved zone edits and leaves the draft alone.
Choose an element to inspect its winning station. Try revision.cwgeom
with revision.json in a second directory, then **Compare two saved runs**.
Both cases are recomputed on request. Confirm that the loads and supports
match before interpreting differences. The menu also accepts sector,
sandwich and strip example pairs. SKYFALL uses the configured Anvil Python,
which needs Coreweave for reading schedules. Standalone uses its own Python.

The same operations from a terminal are

```powershell
python -m anvil.coreweave_analysis demo/first --project demo/baseline.cwgeom --request demo/baseline.json
python -m anvil.coreweave_analysis demo/second --project demo/revision.cwgeom --request demo/revision.json
python -m anvil.coreweave_analysis demo/first demo/second
python -m anvil.coreweave_surface demo/sector.cwgeom demo/sector.json --preview demo/axes.cwmap
python -m anvil.coreweave_sandwich_zone demo/sandwich.cwgeom demo/sandwich.json
```

Keep the entire output directory. Every new run includes the snapshot,
request, results, element map and record. Anvil compares the archived
values to independent recomputation with the recorded formulation. Historical
**Open field map** checks the map digest and compares saved geometry and
schedule revisions. It does not recompute the solve or authenticate the
publisher. Click an element to see values. Gray means unmatched or stale,
blue unassessed, green within the declared maximum-stress limits and red
exceeded. Block selection across the entire coupled panel if any participating
stack changes. An unassessed map reports the station with the largest
absolute local stress component. It does not imply a margin.

Cancel stops the local panel worker. It can leave a partial output folder.
Use a fresh destination to retry. Recomputing a saved case never changes
its stored inputs. These panel directories and maps are distinct from the
[section and coupon study index](coreweave-studies.md).

## Historical shell loads and material screening

For the existing isotropic shell path, use aligned global coordinates and
a single flat checked patch. Its selected zones together must exactly cover
the patch. A boundary through an element requires remeshing. Generate a
field with the following command, replacing the project and archive paths.

```
python -m anvil.coreweave_field panel.cwgeom shell-run skin cruise output-field A B
python -m anvil.coreweave_screen panel.cwgeom cases.json output.cwmap
```

The field command prints the header digest used by read_chunk. Keep it
with the study. Each chunk retains up to 288 complete six-component
stations including global position, weight, local frame and element.
The screen command reads the original verified shell runs. A minimal
cases.json looks like

```json
{"zones":["A","B"],"factor":1.0,"cases":[
  {"case":"cruise","run":"shell-run","patch":"skin"},
  {"case":"pull","run":"second-run","patch":"skin"}]}
```

Use the material hashes in the unassessed map's report.materials to
identify the exact elastic materials. Add a cards object keyed by those
hashes. Values are Anvil AllowablesCard records with the matching
material_sha256, orthotropic_plane_stress kind, Pa units, positive
tension_1, compression_1, tension_2, compression_2 and shear_12 limits
under values_pa, source, revision, qualification, qualification_basis and
common environment (temperature_k and condition). Use only checked values
for those materials. For flat and cylindrical direct solves the same cards
and factor go under policy in the generated request. Omit cards for
unassessed work. Each envelope uses one common policy. Ties choose the
first station within an element and lexical case ID across cases. Missing
or inconsistent cases cannot be silently mixed. One-way shell loads remain
historical even when their receiving laminate is edited.

## Model boundaries and acceptance

| Study | Supports and formulation | Local benchmark |
|---|---|---|
| Flat | [Thin panel](coreweave-panel.md), clamped at x=0, global distributed end force and/or local end moment, or common prescribed end extension. tip_m is the edge translation averaged with trapezoidal weights. | Two equal strips with zero Poisson coupling swap 600 N and 50 N under 20 µm extension. Compare thin axial strain energy and interior stress with a separate CalculiX 2.23 coupon. |
| Cylindrical | Verified constant radius, outward positive normal, arc along the given tangent, uniform generator restraint. Center is the axis point below the start edge at y=0. Tangent cross generator defines the start meridian. The seam is a chart label. | Two Gauss stations per arc cell. Compare the 80 mm radius quarter-turn with the [analytical sector](coreweave-cylinder.md), test rigid rotation, mesh convergence and flat limit. |
| Sandwich | Rectangular Reissner–Mindlin panel with bilinear u, v, w and director rotations. Edge-midpoint shear tying, 2×2 integration, face ABD around the explicit gap and directional core shear. Simply supported at both x ends with a centered line force. | Face and shear work divided by force give separate load-averaged displacement contributions. Verify force and energy error below 1e-4, 8/16/32 element refinement, ribbon rotation and core thickness. |
| Strip | Set mode to free-moment-strip for a symmetric uncoupled stack. Condense transverse moment and use uniform aligned core shear. | At 64 elements compare each displacement contribution with the [M15 strip](coreweave-sandwich.md) and total with a separately refined 128-element strip. |

For sandwich panels, perfect bonding, negligible core in-plane stiffness,
uniform through-core shear and linear response are assumptions. Positive
force acts toward local +z. Core shear is stored in panel and ribbon
coordinates. The through-thickness platen test is separate. Remove
platen_pa when compression data is unavailable. No interface peel,
debonding or sandwich allowables are evaluated. Keep the mesh below the
250,000 retained face sample limit. The numerical strip, panel and
cylindrical examples do not establish general shell validity.
