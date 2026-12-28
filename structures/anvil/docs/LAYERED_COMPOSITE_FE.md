# Layered composite finite elements

ANVIL can now author and execute a rectangular laminate panel as explicit,
conforming C3D20 solids in CalculiX 2.23. Every authored ply has its own material
section and global material frame, with one to eight elements through that ply.
Shared interface corner and midside nodes enforce perfect displacement bonding.
This is a native 3-D boundary-value solve; the existing CLT section calculator
is used only as one independent thin-limit benchmark.

The modal provides JSON authoring with a complete example, draft validation,
input export, native execution/cancellation, retained-run replay, a 3-D view of
ply regions or displacement, and paginated review of every integration point.
Selecting a ply isolates its geometry and its local stress/strain table. Geometry
and result review use the archived case after replay; draft edits remain separate.
Deformation scale affects visualization only. Stress tensors are never smoothed
or converted into nodal contours. Draft key: `layered_composite`.

## Authored problem and material contract

- SI metres, newtons and pascals; static linear elasticity, small strain and
  displacement. Maximum 32 plies and 2,500 C3D20 elements.
- A rectangular panel with orthonormal global `axis_x`, `axis_y` and origin.
  The origin is at the length/width corner of the laminate midplane. Stacking
  proceeds from negative to positive panel-normal coordinate.
- All translations at the length-origin face are clamped. Global `tip_force_n`
  is distributed as constant traction across the complete opposite end face.
  Positive `top_pressure_pa` acts opposite the normal on the last ply's top face.
  Eight-node face integration retains negative corner weights; resultant force
  and moment are tested independently.
- Every material requires `E1`, `E2`, `E3`, `nu12`, `nu13`, `nu23`, `G12`, `G13`,
  `G23`, a name and a source. The full reciprocal compliance must be positive
  definite. No 3-D constants are inferred from a plane-stress card or COREWEAVE
  manufacturing schedule.
- Every ply requires an explicit material ID, thickness and orthonormal global
  `axis_1`/`axis_2`, sharing the panel normal. Defaults do not invent ply angles.
  The example explicitly declares synthetic 3-D properties, with no allowables.

`*STATIC,SOLVER=SPOOLES` is deliberately retained in every deck. The tested
Windows 2.23 PaStiX build reported completion for an off-axis bending case with
free-node force residual 0.219 and energy/work residual 0.531. Those runs were
rejected. SPOOLES passes the original checks; no physical tolerances were widened.
An executable without SPOOLES support cannot execute this adapter successfully.

## Independent replay and downstream contract

`anvil.layered_composite_native.read_layered_composite_run(path)` returns
`{case, result, report, directory}` after bounded inventory/hash validation,
exact input regeneration and complete independent numerical replay. It needs
no solver for replay. Native identifiers, authored geometry, C3D20 connectivity,
all 27 integration points, full global stress/strain tensors, and nodal native
displacements and forces must agree.

Replay derives strains from nodal displacements and exact C3D20 derivatives,
rotates tensors into each ply frame, applies the full 3-D compliance inverse
with engineering shear, integrates stress forces and strain energy, and compares
native energy, applied-force equilibrium, reaction moments and external work.
The residual limit is 2e-4; maximum displacement/span, principal strain, and
integration-point infinitesimal rotation magnitude (radians) are each limited
to 0.01. Complete raw path ancestry rejects symlinks and Windows reparse points.
Componentwise native text rounding is propagated through
derivative and stress-force operations. FRD geometry also accounts for the
writer's float32 conversion before E12.5 formatting. Authored geometry remains
the quadrature geometry. Cancellation and failed numerical checks retain an
explicitly failed archive, which the result reader refuses.

| Result field | Meaning |
| --- | --- |
| `kind` | `layered_composite_result` |
| `request_sha256` | Digest of the complete validated authored case |
| `element_ply[e]` | Zero-based authored ply index |
| `ply_material_ids[p]` | Material ID for authored ply `p` |
| `ip_stress_local_pa[e][q]` | Unaveraged material-frame stress at native point `q` |
| `ip_strain_local[e][q]` | Unaveraged material-frame tensor strain |
| `ip_stress_pa`, `ip_strain` | Matching global tensors |
| `tensor_components` | `11,22,33,12,13,23` |
| `strain_shear_convention` | `tensor`; engineering gamma is twice these shear entries |
| `ply_review` | Per-ply component minima/maxima and material identity |

The consumer must replay the complete retained native source before using the
tensors. Strength assessment requires separately authored, applicable allowables.
Ply maxima are not failure indices, and a checked elastic solve is not a strength
or airworthiness finding.

## Reproduction and measured validation

```powershell
python -m anvil.layered_composite_native --case structures/anvil/examples/layered-composite-panel.json --calculix <ccx-2.23.exe> --output <runs>
python -m anvil.layered_composite_native --inspect <retained-run>
python structures/anvil/scripts/validate_layered_composite_fe.py --calculix <ccx-2.23.exe> --output <new-validation-folder>
python -m pytest structures/anvil/tests/test_layered_composite_fe.py
```

Set `ANVIL_LAYERED_COMPOSITE_NATIVE_TEST=1` and `ANVIL_CALCULIX_EXECUTABLE` to add
the native solve/archive corruption test. The benchmark script always executes
21 fresh native cases and independently replays each. It writes a bounded summary
beside the complete native evidence. Hidden Qt acceptance tests cover incomplete
drafts, reopening, geometry/field selection, per-ply tensors, stale results,
cancellation, close-during-run, and preserving the host's active solid case.

Measured December 9, 2026 with CalculiX 2.23, executable SHA256
`e18360eb32a5cd48f91a212c57069212cd8e27d2f798a599a78106bd0b3ecc1f`:

| Four-ply stack / load | nx=4 | nx=8 | nx=16 | nx=32 |
| --- | ---: | ---: | ---: | ---: |
| 0/90/90/0 membrane, CLT tip error | 0.0090% | 0.0243% | 0.0665% | 0.1353% |
| 0/90/90/0 bending, CLT tip error | 1.5244% | 0.3321% | 0.0480% | 0.0059% |
| 30/-30/-30/30 membrane, CLT tip error | 0.7816% | 0.0107% | 0.2881% | 0.4098% |
| 30/-30/-30/30 bending, CLT tip error | 14.6037% | 7.8333% | 4.7115% | 3.6001% |

These are 1 m by 0.04 m panels with four 0.001 m plies. The independently
assembled plane-stress CLT matrix supplies the free-transverse-resultant beam
limit: axial compliance `L (ABD^-1)[0,0]/b`, bending compliance
`L^3 (ABD^-1)[3,3]/(3b)`. Tip displacement is load-weighted from external work.
Actual 3-D clamp, loading and edge layers differ from this idealization, so the
membrane discrepancy need not decrease monotonically. The off-axis bending
comparison remains 3.60% from that limit at the finest mesh; this is explicitly
not a claim of general laminate-shell convergence. Both bending sequences must
improve monotonically, and every native run must separately pass the unchanged
physical residual gate.

The script additionally checks arbitrary global 3-D rotation/translation and
doubling the number of elements through every ply. Local tensors and compliance
must remain consistent under rotation; the through-thickness compliance change
must remain below 0.2%. An unsymmetric two-ply 0/90 case separately exercises
extension/bending coupling: membrane and bending compliance differ from the
full-ABD reference by 0.00115% and 0.07737%, respectively. Its membrane-induced
transverse deflection is checked against the nonzero B-coupled thin reference.
Local evidence is retained under `C:/workspace/anvil-layered-fe-20261209-acceptance-final`.

## Scope and references

This increment covers planar rectangular solid laminates, complete 3-D elastic
tensors and perfectly bonded interfaces. It does not provide curved laminate
shells, cutouts, ply drop-offs, arbitrary assembly constraints, cohesive laws,
delamination, progressive damage, thermal/moisture strain, dynamics, buckling,
fatigue, strength allowables, or aircraft qualification. Free-edge/interlaminar
point stresses require a dedicated mesh-convergence study before engineering
interpretation. An explicit solid layer model is more expensive than a layered
shell model; the latter remains a separate qualification task.

- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf): C3D20 uses 3x3x3
  quadrature; `*ELASTIC,TYPE=ENGINEERING CONSTANTS`, `*ORIENTATION`,
  `*SOLID SECTION`, `*EL PRINT,GLOBAL=YES`, and static solver selection define
  the deck and native tensor conventions.
- [CalculiX FRD writer](https://github.com/Dhondtguido/CalculiX/blob/master/src/frd.c):
  float coordinate output precedes ASCII formatting.
- [Roylance, MIT, Laminated Composite Plates](https://ocw.mit.edu/courses/3-11-mechanics-of-materials-fall-1999/f193c908ec10d95c0bc67c904b65397a_MIT3_11F99_laminates.pdf):
  tensor/engineering shear transformations and independently integrated laminate
  A/B/D stiffness used in the thin-limit comparison.
