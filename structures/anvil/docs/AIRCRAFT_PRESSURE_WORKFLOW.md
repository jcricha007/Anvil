# Aircraft CFD wall to structural volume

Validated December 9, 2026. Use **Exchange > Prepare solid from CFD wall** to
generate a new structural mesh inside a verified, closed WHISPER wall.

## Why this path is needed

Vulcan's repaired direct CAD mesh is valid, but independently generated surface
facets are not necessarily compatible for pressure projection. The 25 mm direct
CAD mesh and retained aircraft CFD wall failed the existing local projection
checks at thin features. A 1 mm distance probe found a 1.14429 mm gap; a separate
3 mm probe still failed the local facet-size criterion. These refusals are
retained; the transfer tolerances were not changed to accept the case.

The new path uses only the CFD wall triangulation. It fills that closed wall
with a new structural C3D10 volume, keeps the exact corner coordinates/facets and
straight mid-edge nodes, then independently verifies element geometry, boundary
identity, orientation and integrated volume. WHISPER's exterior fluid tetrahedra
are never passed to the structural solver.

## Workflow

1. Finish WHISPER and select its run, Windows capsule or verified pressure bundle.
   SKYFALL can supply the current linked source before an ANVIL volume mesh
   exists. The candidate must match both the installed geometry domain and the
   captured CAD bytes; changing the CAD locally requires sharing it again.
2. Choose the closed wall marker and interior target spacing. Saved pressure
   bundles retain their captured marker, opposing pressure and convergence policy.
3. Optionally enter a fixture box as minimum/maximum SI coordinates. This creates
   a named node set; it does not silently apply a clamp. Coordinate extrema also
   become node sets when within the existing workbench selection budget.
4. Generate and inspect the mesh. Applying it explicitly replaces the active
   mesh and assignments. Failed or canceled work cannot replace the active model.
5. Set material and explicitly fix the intended node set in the workbench.
   **CFD pressure load case / results** automatically selects shared-boundary
   quadratic transfer for this mesh. Preview, solve and review normally.

The generated mesh archive retains the complete verified CFD pressure source,
meshing request, numerical geometry checks and source identities. Reopen checks
the source again and recomputes the shared boundary/volume checks. It does not
accept a mesh solely because its stored hash matches a manifest. Open CFD
patches, reversed normals, changed evidence, incompatible boundaries and excess
node/element counts are refused. No CAD healing or tolerance relaxation occurs.

## Native aircraft evidence

Pinned source CAD:
`1219d169b0fa1e384f1a231692b60c99073a0d55bf17ae4d5cba7ee5c0c347cf`.

| Quantity | Result |
|---|---:|
| CFD wall points / triangles | 21,220 / 42,440 |
| New structural nodes / C3D10 elements | 135,712 / 68,288 |
| CFD wall enclosed volume | 0.0307368505237690 m3 |
| Relative structural/wall volume difference | 3.39e-16 |
| Baseline Mach / angle of attack | 0.3 / 2 degrees |
| Mapped force [N] | (85.9730, 2.15827, 742.6962) |
| Maximum baseline displacement | 0.0001203961 m |

The baseline replays the retained converged SU2 aircraft field and runs fresh
CalculiX 2.23. All eleven structural acceptance checks passed. The material is
E=70 GPa, nu=0.33; the explicit central fixture box is x=0.70–0.85 m,
y=-0.08–0.08 m, z=-1–1 m. The pressure-to-force mapping preserves resultant force
and moment without surface projection.

A separate fresh SU2 8.5 run at Mach 0.3/alpha 3 degrees completed in 434.703 s and
passed all 19 numerical pressure-release gates. The resulting wall also passed
fresh shared-boundary volume generation/replay with the final archive schema.
Measured CL=0.5026040008 and CD=0.07200050583 are numerical screening values;
mesh/domain independence and experimental agreement are not established.

The real Qt workbench automatically selected this fresh pressure source, mapped
and solved the shared quadratic mesh, and displayed the verified result. At
E=70 GPa the maximum displacement was 0.1480017512 mm. Editing E to 140 GPa
through the normal field event invalidated the active result and triggered the
SKYFALL material rerun, producing 0.0740008656 mm. The full displacement vectors
agreed with half the original response to a relative error of 2.70e-7. Both
native solves passed all eleven structural checks and retained the exact CFD
run ID, execution hash and pressure hash. Earlier archives remained unchanged.
Native workspace capture/restore preserved case and CAD without restoring an
accepted result automatically.

Reactive geometry updates retain the explicit meshing request and named fixture
selection, rebuild from the current verified closed wall, restore material and
supports, then preview pressure before solving. Arbitrary node IDs and numbered
CAD face selectors cannot be guessed onto a new mesh. Source identity is checked
before mesh application, preview, solve and result loading. Queued host
cancellation is handled before a ready result can be applied.

The native reactive path was also exercised through the actual SKYFALL host
dispatch and its complete job payload. Fresh Gmsh regeneration and pressure
preview retained the 3,594-node box fixture, 30 mm interior spacing and locally
edited E=105 GPa. All boundary matching gaps were zero. Four source-change
guards refused progression before meshing, mesh application, pressure preview
and solving, while earlier archives remained unchanged. This probe used the
same pinned CAD and retained CFD field; it did not compute a changed geometry.

The focused mesh/pressure/host regression selection passed 71 tests; the final
source/mesh subset passed 37 tests after stricter provenance capture. These
overlap and are not a full-suite count. Coverage includes native closed-wall
meshing, source changes, unsupported geometry, canceled/late Qt completions,
explicit apply, bootstrap before meshing and existing pressure transfer behavior.

Evidence on the validation PC:

- `C:/workspace/anvil-aircraft-direct-transfer` and `...-transfer3mm`: retained
  projection refusals.
- `C:/workspace/anvil-aircraft-workflow`: baseline new volume and native FEA.
- `C:/workspace/anvil-aircraft-cfd-alpha3`: fresh CFD and pressure release.
- `C:/workspace/anvil-aircraft-mesh-final`: final shared-wall archive replay.
- `C:/workspace/anvil-aircraft-qt-live/live-rerun`: actual Qt source selection,
  result display, material rerun and native workspace capture/restore.
- `C:/workspace/anvil-reactive-wall-native-evidence-v3`: actual host job dispatch,
  native wall regeneration, fixture retention and source-guard acceptance.

## Changed HELIX geometry through fresh CFD and FEA

A separate acceptance changed the saved Vulcan HELIX project's `wing.area_m2`
from 0.33 to 0.3333 m2. Its built span changed from 0.960923222 to 0.965715886 m.
Actual owned HELIX exports produced new WHISPER and ANVIL STEP artifacts; a fresh
external fluid mesh was generated from the new CAD, rather than scaling or
relabeling an old mesh. Mach 0.3, alpha 3 degrees and sea-level conditions were
explicitly held for this geometry test.

Fresh SU2 8.5 stopped at iteration 2,561 with density residual -9.00030616. All
19 numerical/integrity pressure-release checks passed within the captured 900 s
budget. The backend, assessment and pressure export took 853.2 s. WHISPER's
overall assessment remains `incomplete` by design: mesh/domain independence,
mass conservation and experimental validation are outside these release checks.

The actual SKYFALL host then dispatched the complete new CFD job to ANVIL. Native
wall remeshing, pressure preview, CalculiX 2.23, independent archive replay and
Qt result loading completed in 251.1 s:

| Quantity | Changed-design result |
|---|---:|
| CFD wall points / triangles | 21,167 / 42,334 |
| Structural nodes / C3D10 elements | 134,693 / 67,576 |
| Structural/wall volume discrepancy | 0.0 relative |
| Nodes selected by retained explicit fixture box | 3,538 |
| Young modulus / Poisson ratio | 70 GPa / 0.33 |
| Maximum displacement | 0.1332894930 mm |
| Structural acceptance | All 11 checks passed |
| Force / moment balance relative errors | 4.18e-9 / 1.66e-10 |

Exact retained source identities:

- CFD run: `wr_840efc34d602781e`.
- CFD CAD SHA-256: `7ef625e254f13366f730382bb1efcf06ca0cf0e02360606d273e09f9fc65f82e`.
- ANVIL CAD SHA-256: `fedbaef53a86d60150a338ed9a626ed2f9b32d3533fcace9862547d43976c328`.
- CFD execution SHA-256: `b031f47ca86cc4ab01263d3495af70e765b11bf52fea6ef919e8604062671f3d`.
- Pressure SHA-256: `77af06bda90b83188f9119481e87696971f19f85ba3626238c02cf60cf362c98`.
- Structural source-case SHA-256: `d7075610525f6f39786f72e7bf354dd14d6a468f29b43ee103bc049a59e77ca7`.

The previous CFD source was refused after the design change, and the new source
was refused until ANVIL installed the matching CAD/design binding. The authored
fixture box selected fresh node IDs; old IDs were not carried onto the new mesh.
Earlier archives remained byte-identical. Native capture/restore preserved the
new case and CAD without automatically restoring a verified result. Evidence:
`C:/workspace/anvil-helix-geometry-native/acceptance.json`.

This remains a filled homogeneous body under a declared clamp fixture. Exact
wall transfer does not establish realistic aircraft skin/internal structure,
strength, mesh convergence or aeroelastic qualification. The shell and laminate
workflows provide separately benchmarked structural authoring, not an automatic
conversion of an outer mold line into a complete airframe.
