# Source-bound strength assessment

ANVIL assesses proportional linear stress against explicitly authored allowables.
It replays the selected source's physical checks before computing any ratio. A
failed or unconverged run cannot yield a strength assessment. The UI creates blank
cards; elastic modulus and material names never supply strength data.

## Supported evidence and locations

| Source kind | Field used | Governing location |
| --- | --- | --- |
| `solid` | Verified C3D10 unaveraged four-point stress | Element, integration point, barycentric and physical coordinates |
| `shell` | Verified planar S8 expanded C3D20 unaveraged 27-point stress | Element, integration point and natural coordinates |
| `airframe_shell` | Verified joined/curved S8 expanded C3D20 stress | Named patch, element, integration point and natural coordinates |
| `laminate_section` | Verified CLT local material-axis stress at both faces of every ply | Ply, face, z and material angle |
| `layered_composite` | Verified orthotropic C3D20 unaveraged 27-point stress in ply axes | Ply, element, integration point, natural coordinates and authored axes |

The airframe and layered adapters require their respective capability PRs. They
are lazy imports, so existing solid, shell and laminate-section workflows remain
usable independently. Thermal/prestress, nonlinear, modal and transient results
are not accepted: the proportional scaling below would require a different load
decomposition. A WHISPER one-way pressure job may supply its checked `solid` child
archive. That assessment preserves the structural archive; its CFD/transfer
provenance remains in the parent pressure job and is **not** claimed captured by
this structural-strength archive.
For an FSI-derived static state, the factors freeze that transferred load pattern;
they do not rerun the fluid solve or predict load redistribution during deformation.

Native solids store xx,yy,zz,xy,yz,zx; shell and layered adapters store
xx,yy,zz,xy,xz,yz. The strength solid adapter explicitly reorders those components.
Nodal/extrapolated/averaged stress is never used for assessment. Integration-point
screening does not establish the peak at a singularity or a converged free surface
stress. CLT face extrema are exact for its piecewise linear through-thickness
stress field; that is a section calculation without a structural FE mesh.

## Explicit allowable evidence

Each card declares `units: Pa`, positive strengths, source citation/identifier,
revision, temperature in K, environmental condition, qualification tag and
qualification basis. `unqualified` and `user_declared_qualified` are the only tags.
ANVIL never independently establishes that a card is qualified. The assessment
environment is a user declaration and must exactly match every card; no hidden
temperature/moisture interpolation or knockdown is performed. Applicable process,
material batch, damage state, statistical basis, test direction, strain rate,
operating environment and design factors belong in the supplied evidence. The
user must already include any required knockdowns in the positive allowable.

Cards are bound to a SHA-256 of the source's full elastic material record, and the
request binds the exact case and checked evidence hashes. Geometry, orientation,
ply assignment and loads participate in the case identity. The same display name
with different material constants cannot reuse a card silently. A card is required
for every used material assignment, with no unknown/extra assignments. Airframe
patch cards are keyed `patch:<name>` so each assignment is explicit even when
several patches share elastic constants.

## Criteria and load factor

Let `L > 0` be the authored load factor and `s` the source stress. The assessment
uses `L*s`. For each nonnegative criterion demand `D` and explicit positive
allowable `A`, utilization is `U=D/A`, reserve factor is `RF=A/D`, margin is
`RF-1`, and the threshold total factor relative to the source load is `L*RF`.
RF is an **additional** positive proportional multiplier on the factored stress.
It solves `U(RF*L*s)=1` for the degree-one criteria implemented here. It is not a
nonlinear collapse or ultimate-load prediction. For `D=0`, RF/margin/total factor
are null and the explicit state is `zero_demand_unbounded`; JSON never contains
infinity. The maximum utilization governs, with deterministic first-location
selection on exact ties. All evaluated samples contribute to each envelope.

Isotropic cards select one or more of these explicit keys:

| Key | Demand compared with the supplied allowable |
| --- | --- |
| `von_mises_yield` | sqrt(((p1-p2)^2+(p2-p3)^2+(p1-p3)^2)/2) |
| `principal_tension` | max(p1,0) |
| `principal_compression` | max(-p3,0) |
| `maximum_shear` | (p1-p3)/2 |

Here p1 >= p2 >= p3 are principal stresses. `maximum_shear` is compared with an
explicit **shear stress allowable**; it does not silently divide a tensile
allowable by two. To reproduce a Tresca yield threshold, the author must explicitly
supply the appropriate shear limit and its basis. Principal tensile/compressive
screening is independent; it does not implement a Mohr-Coulomb interaction.

Composite cards use the noninteracting maximum-stress (Jenkins) criterion in
material coordinates. Plane-stress cards require `tension_1`, `compression_1`,
`tension_2`, `compression_2`, `shear_12`. Three-dimensional cards additionally
require `tension_3`, `compression_3`, `shear_13`, `shear_23`. All values are positive
magnitudes. A positive normal stress uses its tensile allowable, a negative one
uses its compressive allowable, and shear uses absolute stress. The governing
utilization is the maximum component ratio over all retained ply locations.
Separate mode rows retain tensile/compressive/shear governing locations and RFs.
Plane-stress cards cannot be applied to a 3D layered field and discard transverse
stress. This is first-ply allowable screening, without interactions, redistribution,
progressive failure, interlaminar fracture/delamination or damage evolution.

Status `within_declared_allowables` means all selected ratios are <=1;
`allowable_exceeded` means at least one is >1. Neither asserts aircraft safety,
material failure, certification or ultimate strength. Buckling, fatigue, joints,
bond/fastener capacities and model/mesh convergence require separate analyses.

## Workflow and portable replay

Open the Strength assessment tool, choose the checked source kind and run folder,
then **Replay source / prepare blank cards**. Enter provenance, environment and
allowables in the JSON editor; blank values are deliberately invalid. Isotropic
authors may remove unused criterion keys, making the scope explicit. Review
reports governing locations, load factors, reserve factors, margins, evidence and
qualification declarations. Changes invalidate the displayed result. Raw incomplete
drafts persist under the host workspace's bounded `strength` key; the dialog never
promotes an analysis into the active solid job. Source replay, capture and CSV run
in cancellable background workers. Closing waits for cancellation completion.

**Save portable assessment** copies the complete regular-file source archive,
checks byte identities during capture, independently replays the copy and writes
the request, result and inventory. **Open assessment** replays source physics and
recomputes every criterion/location; changing result JSON and updating checksums
cannot manufacture a margin. Native source rehashing must also survive the owning
solver's independent geometry/deck/constitutive/equilibrium/energy checks. The
checks establish internal consistency, not cryptographic authorship of arbitrary
externally generated evidence or the truth of user-provided allowables.

CSV exports governing rows for every selected criterion/material, including case,
evidence and assessment hashes, environment, source stress, location, allowable
evidence, RF and margin. Full unaveraged stress fields remain in the captured source
archive. Replay requires no solver executable or original source directory.
Formula-like free-text CSV cells are escaped for spreadsheet viewing; the request
and result JSON preserve exact authored provenance.

CLI after authoring a request:

```sh
python -m anvil.strength_archives --request strength-request.json --source checked-run --output assessments
python -m anvil.strength_archives --inspect assessments/strength-ID --csv governing.csv
```

To create a complete synthetic demonstration for the UI, run
`python structures/anvil/examples/strength_section_demo.py --output demo-runs`.
Its explicitly invented strengths are labeled unqualified software-verification
data in the request, assessment and CSV.

## Primary references and independent benchmarks

- [SOLIDWORKS: maximum von Mises stress criterion](https://help.solidworks.com/2017/english/solidworks/cworks/r_maximum_von_mises_stress_criterion.htm): principal-stress formula, allowable/demand factor and pure-shear threshold sigma_y/sqrt(3).
- [SOLIDWORKS: maximum shear stress criterion](https://help.solidworks.com/2022/english/SolidWorks/cworks/r_Maximum_Shear_Stress_Criterion.htm): principal-stress differences and Tresca convention. ANVIL requires a direct shear allowable as documented above.
- [SOLIDWORKS: composite maximum stress criterion](https://help.solidworks.com/2024/English/SolidWorks/cworks/c_Maximum_Stress_Criterion_2.htm): material directions, sign-dependent normal strengths, absolute shear and RF=1/FI; no component interaction.
- [COMSOL Structural Mechanics theory: safety factor evaluation, Jenkins criterion](https://doc.comsol.com/6.4/doc/com.comsol.help.sme/sme_ug_theory.06.049.html): nine explicit orthotropic normal/shear strengths in local coordinates.

`test_strength_assessment.py` tests exact uniaxial, compression, hydrostatic, pure
shear and triaxial benchmarks; arbitrary rigid tensor rotation; dimensional
scaling; zero demand; sign-dependent 3D shear; a closed-form laminate bending
face and 30-degree material-axis transformation; load-factor RF threshold;
case/material/evidence/environment binding; incomplete cards; cancellation;
portable relocation; extra/linked files; and result/card/source tampering after
rehashing. `test_strength_ui.py` exercises the actual Qt modal workflow and
incomplete-draft/cancellation/stale-result behavior.

`tests/strength_native_acceptance.py` runs against retained native solver acceptance
outputs for C3D10, planar S8, curved/joined S8 and layered C3D20. Its explicit
100 MPa cards are synthetic test fixtures, never reusable engineering data.
The evidence report records source identities and governing native locations.
The observed Windows acceptance record is retained in
`evidence/strength-native-20261209.json` (`evidence/strength-native-20261209.json` in OXCART).
