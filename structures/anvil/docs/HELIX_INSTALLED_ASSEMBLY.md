# HELIX installed assembly

See [numerical verification](HELIX_NUMERICAL_VERIFICATION.md) for the Verify
menu, four-level study, common probes, solver comparison and sensitivity runs.
See [quadratic elements and local refinement](HELIX_QUADRATIC_REFINEMENT.md)
for the C3D10 workflow and the wing-root mesh series.
See [distributed joints and local skin resolution](HELIX_DISTRIBUTED_JOINTS.md)
for drilled bearing, adhesive sampling and through-wall checks.

Open **More → Loads and CFD → HELIX installed assembly** in the ANVIL 3D workbench.
This study has its own input snapshot. It does not edit the active solid or the
[reduced wing case](STRUCTURAL_LOAD_PATH.md).

## Active SKYFALL assembly

Apply a connected structure plan in HELIX and share the design with ANVIL
or use **Save and update ANVIL geometry**. Open **HELIX installed assembly**
under **Loads and CFD**. The dialog opens the matching structural kit from
the current STEP and its `.anvil.zip` companion. SKYFALL keeps the pair
together on a saved transfer. When moving the files manually, keep both
names and the directory together. An active `structure.step` inside a
regular kit can also be used directly.

The reader checks file limits, part and schedule identities, and the
assembly digest. Changing the active STEP or companion before preview or
solve requires reopening the dialog. A malformed companion leaves manual
kit selection available. Existing studies reopen independently from their
own retained inputs. Plain STEP designs without a connected plan keep the
existing CAD workflow. The transfer never starts a solve.

## Assembly and load views

Open **Assembly** to filter by member name or role. Select a row to isolate
that member, or use the same selector under the viewport. **Show all**
restores the full aircraft. With a new kit, ANVIL reads the display
triangles from the verified HELIX revision before any meshing. Colours
distinguish skins, hatches, frames, spars and other members. The solver
meshes the corresponding STEP solids independently. Older kits still
support the inventory and display geometry after meshing.

**Preview installed loads** adds **Applied loads** in the field selector.
The table shows the magnitude in newtons of each member's net applied
force. Select a member for its force components, moment about the study
origin, restraints and connections. Green points sample up to 80 fixed
nodes per member. The fixed count includes every restrained node.

After solving, **Reactions** shows restraint resultants and **Joint
resultants** shows the total force from connected members on each part.
Arrow length scales linearly with force relative to the largest visible
resultant. Each arrow starts at the mean node position as a display
convention. A pure couple has no force arrow. Read the moment values and
connector report for the actual load distribution. **Equipment mounts**
shows selected attachment sites. The pressure view shows the retained
primary wall marker. Editing a study clears its results and restores the
original surfaces. Older retained studies without member-level preview
data keep their original result fields.

## Prepare and inspect

1. In HELIX, enable **Internal Structure**, review the joint plan and materials,
   apply the design and export **STEP kit** to an empty directory. Select that
   directory in ANVIL. Earlier exports need a new kit to include the actual
   trimmed contact patches. The STEP alone still supports the wing study.
2. Pick a fixed member. Include a centre and radius in installed XYZ mm to
   clamp only nodes inside a sphere. A blank pair fixes every node on the
   selected body. Check that this matches the actual restraint. Each clamp
   must include at least three noncollinear nodes.
3. Inspect **Members**. Enter any missing elastic values and review density.
   Density-only FOUNDRY pins cannot establish stiffness. Edits become explicit
   per-study overrides. To reuse a reviewed assumption, select a completed
   row and click **Fill blank stiffness from selected FOUNDRY row**.
   Confirm the number of additional members. Only matching source records
   with unchanged names and densities and two blank elastic fields qualify.
   Member forces in N distribute in proportion to each
   element's mass. ANVIL adds consistent tetrahedral loads from density times
   gravity minus frame acceleration. Enter all vectors in the installed frame.
   Mesh mass excludes separate fasteners, adhesive and equipment.
   Review [equipment loads](#equipment-loads) before previewing. The report
   adds selected equipment to mesh mass for the loaded mass total.
4. Inspect **Seats**. These are additional locked attachments, including neutral
   controls, hinge pins, the tail and spar stock where present. Edit the part
   pair, total stiffness and node search distance, add rows or remove proposals.
   Review each assumption. No component may float. A sleeve contact transfers
   force to its actual skin. The sleeve is separate from the installed spar.
   An unattached contact cannot be reintroduced by a duplicate seat.
5. Check global size and effective stiffnesses. On **Mesh** select linear
   or quadratic elements and optional root and bore sizes. Confirm the assumptions and
   preview into a fresh study under an output directory outside the kit.
   Check material overrides, applied force and moment, fixed nodes, joint
   sites and volume changes. Inspect the complete fitted geometry with
   **Transparent skins**. Any input edit requires a new preview.
6. **Solve preview** checks the retained inputs, assembles the linear
   system, solves it, verifies equilibrium and saves the fields. Choose
   displacement or element von Mises stress. The report lists the loads
   on each body, interface resultants and slip. Positive connector force
   acts on member A. **Reopen** recalculates the load vector, stiffness,
   reactions and stresses from retained displacements.
7. Repeat with smaller targets or raise the element order on the same
   parent mesh. **Compare mesh** requires the same installation, evidence,
   support and loading. It reports movement and
   stress differences relative to the finer mesh. A two-level comparison
   does not establish convergence.

## Equipment loads

In HELIX, apply **Internal Structure > Assembly review** before exporting
the structural **STEP kit**. Use that directory in ANVIL. The separate
inspection export contains fit geometry and lacks structural contact data.
Re-export older kits to capture the latest equipment and service edits.
Use matching application versions. Equipment layouts use version 2 of
`load-path.json`. Machined service regions use version 3. Earlier readers
stop when they encounter a newer version.

1. Open **Equipment**. The kit includes each battery, servo, avionics box
   and payload as mass in kg and installed CG (shown in mm). The connection
   plan can also contain **Other installed mass**. Check its scope to avoid
   counting the same item twice. Choose **Exclude from this study** for any
   item left out. Every decision is recorded.
2. Choose a receiving member for each included item. Set the centre and radius
   in mm of a sphere around the mounting area. The initial centre is the
   equipment CG. Move it to the physical attachment. Use **Add another
   attachment** to share one mass between up to twelve patches. Enter a
   total isotropic stiffness in N/m per patch. Every patch must capture
   surface nodes. The union must contain at least three well-spaced,
   noncollinear nodes. Patches for the same item cannot share a node.
3. Review **Study** for machined regions and **Seats** for proposed hatch
   attachments. Legacy version 2 kits list omitted openings on Equipment.
   Re-export those kits to mesh the cuts.
4. Preview and select **Equipment mounts**. Isolate a member to inspect
   its orange surface nodes, the cream CG marker and the line between
   the CG and node mean. A sphere can select opposite sides of a thin wall
   or more than one patch. Adjust it and preview again if necessary.

The static load for each item is its mass times gravity minus its mass
times frame acceleration. A single patch uses minimum-norm nodal forces.
For multiple patches, ANVIL divides each patch stiffness equally between
its nodes and solves rigid-body force and moment balance about their
stiffness-weighted centre. Each patch total therefore stays independent of
its node count. The report shows patch resultants and ideal spring travel.
Scaling all stiffnesses equally changes spring travel but preserves the
forces. The allocation assumes fixed spring bases. Subsequent airframe
flexibility does not redistribute the equipment forces. The preview
lists each resultant about the study origin. Reopening recomputes the
loads from the retained kit and the reviewed mounting areas. The model
adds no equipment stiffness to the airframe matrix, rotational inertia or
individual fastener reactions. Mesh comparisons should check how the
selected area changes with resolution.

### HELIX integration checklist

- [x] Carry the active assembly through live and saved SKYFALL transfers.
- [x] Review the installed surfaces before meshing, isolate members and
  display applied forces, restraints, reactions and joint resultants.
- [x] Retain layout identity, SI equipment mass and CG, and omitted skin
  edits in the structural kit pinned by the assembly STEP.
- [x] Require explicit load destinations or exclusions and record acceptance
  of nominal skins. Restore those choices on reopen.
- [x] Check both tetrahedral orders, offset moments, body acceleration,
  pressure superposition and replacement of retained pressure evidence.
- [x] Exercise a 59-solid aircraft from export to preview, solve, replay and
  verification. The 40 g avionics example used 33 surface nodes on Frame.02,
  134 HELIX joints, 12 additional seats, a fixed Frame.03, 14 mm linear
  tetrahedra and illustrative isotropic properties. Its 375,634 elements
  passed equilibrium and energy checks. This was a mechanical load case.
  The combined pressure regression used a separate manufactured field.
- [x] Machine service openings in clear skin regions, mesh removable panels
  separately and propose reviewable hatch seats.
- [ ] Replan joints when a service opening crosses an existing load path.
  The exporter stops on conflicts to protect measured contact patches.
- [x] Share equipment forces and moments across multiple structural members.
- [ ] Qualify the moving-support mount stiffness against measured data.
- [x] Verify a matching WHISPER flight and installed equipment together
  across multiple mesh sizes on the same reviewed airframe revision.
- [x] Combine a reviewed flight, installed masses, member forces and
  maneuver acceleration in a named case and check the source resultants.
- [x] Screen member yield margins with explicit sources and flag mesh
  sensitivity using three solved levels.
- [ ] Resolve mesh-sensitive skin peaks and validate the restraint and
  connection assumptions before using the example for design decisions.

## Combined loads (F)

1. On **Study**, name the load case and specify gravity and aircraft frame
   acceleration in installed XYZ. **Set vertical load factor** sets only
   frame Z to gravity Z plus the requested factor times 9.80665 m/s².
   With standard gravity along -Z, 2 g gives frame Z of +9.80665 m/s².
   Structure and mounted equipment see gravity minus frame acceleration.
   Member forces and flight pressure stay at their entered values.
2. Under **Equipment**, assign each mass once or exclude it. Under
   **Members**, add any independent forces. Do not duplicate equipment
   weight in the force column.
3. On **WHISPER**, use **Use current SKYFALL flight** with the active
   assembly or choose retained evidence manually. The linked option checks
   the active assembly and current WHISPER selection before preview and
   solve. A reopened study uses its captured evidence independently.
   Verify the marker, opposing pressure and actual flight conditions.
   A load factor does not establish trim or generate a new CFD field.
4. Review the source table at the start of the preview report. Forces are
   in N and moments in N m about the chosen origin. ANVIL uses element
   mass centroids, equipment CGs and the original integrated wall loads to
   check the assembled nodal totals. A mismatch above 1e-9 times the sum
   of the source magnitudes plus 1e-9 in the corresponding unit blocks
   the preview. Reopen a solved case and change the name or settings to
   create another preview. The name alone does not change mesh comparisons.

## Member strength and mesh review (G)

Open **Strength** after solving or reopening a study. The table starts with
the highest peak von Mises stress. **Show stress** isolates a member and
marks the centre of a peak element. The XYZ readout locates the element,
including for C3D10 where the peak is evaluated at integration points.

Select a ductile isotropic member, enter its yield limit in MPa and record
the source, revision and operating condition. Choose **Apply**. The default
safety factor is 1.0. Set the factor required for the study. ANVIL divides
the yield limit by the product of the factor and peak von Mises stress in
the same units, then subtracts one. A negative margin exceeds the factored
limit. Unassigned limits and zero stress leave the numerical margin blank.
**Lowest margin** considers only members with numerical margins. ANVIL
never infers a limit from density, elastic constants or a material name.

Open the finest study and select **Check 3 meshes**. Select the coarsest
and then the intermediate solved study. The worker replays all three and
checks the STEP, supports, assignments, connections, loads, equipment
and pressure packet identities. Keep one element order. Refine global size,
local sizing or the skin probe consistently across both steps. To compare
element orders use **Compare mesh** separately.

For each step, ANVIL checks the absolute changes in peak stress and peak
displacement relative to the finer values. **Stable** requires both changes
within the selected limit (initially 5%), more cells on the member and
peak motion no greater than the longest edge of the previous peak cell
on both steps. A zero reference or failed check gives **Review**. Examine
the two changes and peak shifts under the table. Stability under these
checks alone cannot establish asymptotic convergence or remove a stress
singularity. Assess local resolution, boundary conditions and joint loads.

**Save report** writes a new JSON file outside the current study with the
solution and preview identities, member values, applied limits and any
mesh series. **Load limits** accepts criteria from a report for the same
solved case and recomputes the margins. Saved result rows and comparison
outcomes are never imported. Save before leaving the review. This linear
yield screen excludes composite ply failure, buckling, fatigue and joint
failure.

### Combined WILLOW check

The 59-member installed case below uses the retained aircraft pressure
from the worked example, the same fixed Frame.03 and illustrative
stiffnesses. Structural STEP and pressure packet IDs begin with
`b3275772409f` and `93029b27fb1f` respectively. All three C3D4 studies
used gravity (0, 0, -9.80665) and frame acceleration (0.5, 0, 9.80665)
in m/s². The HELIX 1 kg mass at (700, 0, 0) mm acts through Longeron.02
and Longeron.04 with 26 mm patches at (700, -85, 0) and (700, 85, 0) mm
and 1 MN/m each. The retained wall field is unchanged. This is a
restrained 2 g example with no trim calculation.

| Target | Cells | Reaction Z (N) | Peak movement (mm) | Peak stress (MPa) | Peak member |
| --- | ---: | ---: | ---: | ---: | --- |
| 14 mm | 377,237 | -272.150 | 0.568 | 74.35 | Wing.Right.Skin |
| 12 mm | 413,889 | -272.089 | 0.656 | 59.85 | Wing.Right.Skin |
| 10 mm | 479,357 | -271.672 | 0.779 | 40.96 | Fuselage.Skin |

All studies solved and replayed. Source budget errors stayed below
5e-11 N and 6e-12 N m. At the 5% setting 58 of 59 members require
review, including the fully fixed frame with zero displacement.
Fuselage.Skin peak stress changed by 47.46% on the final step while
its maximum displacement changed by only 0.53%. The example demonstrates
mesh sensitivity. It supplies no qualified material allowables.

## Connections and equipment (I)

Under **Joints**, enable **Review load paths and joints**. The preview lists
members with only one neighbour, possible rotational mechanisms and joint
samples near hatch nodes. Select a member in **Assembly** to see its shortest
connection count to a restraint. Disconnected bodies still block the solve.
These are geometric diagnostics. Nearby nodes do not prove interference.
Openings without a panel have no retained surface and require a HELIX review.

- [x] Use a separate effective wing-root bond modulus. Combine it with
  **Distribute adhesive** on a kit carrying measured bond patches. The
  reported peak traction is the largest spring force divided by its share
  of the adhesive area. It is a resultant demand, without peel separation.
- [x] Use drilled bearing with the HELIX hole and pin diameters. Review
  peak inward motion and the tributary area fraction reaching radial
  clearance. Optional preload is reduced conservatively by absolute axial
  demand. Friction capacity equals the selected coefficient times the
  remaining clamp load. Compare excess shear separately per member.
  This screen does not change the bilateral bearing stiffness.
- [x] Couple multi-patch mounts to moving supports. The preview retains the
  initial CG force and moment. In the solve, six rigid equipment coordinates
  interact with area-independent patch stiffness totals. The connector
  term includes the self-equilibrated correction. Use the **moving supports**
  report for final patch forces, moments and travel. Do not add these twice.
  Single patches keep their prescribed loads. CalculiX cross-checks require
  the simpler spring model.
- [ ] Measure stiffness and preload, resolve nonlinear clearance, contact
  and friction, and verify any revised service geometry in HELIX.

## Boundary conditions (J)

Use **Loads** for additional fixed patches and applied loads on named
members. The first clamp stays on **Study**. Choose **Report each support
reaction separately** to recover signed XYZ forces and moments about the
common origin. Overlapping clamps cannot be separated and block that mode.

- [x] Apply propulsion, gear, hinge, launch, recovery or other forces
  and couples. Use mm for the centre and radius, N for force and N m for
  torque about that centre. The worker distributes the wrench over surface
  nodes using tributary areas and checks both resultants. A sphere can
  pick up both sides of a thin member. Review placement and resolution.
- [x] Choose **Free flight** with zero prescribed frame acceleration for
  static inertia relief. Physical clamps are disabled. The mesh must be
  connected. The worker computes translation at the installed CG and
  angular acceleration from the complete force and moment. It includes
  both the continuum and included point masses. The equipment preview
  shows external loads before relief. The solver distributes equipment
  inertia at its CG using the same mounting model.
- [x] Check the six equilibrium residuals. Six numerical coordinates fix
  the rigid nullspace during factorization. The recovered displacement
  has zero translation and rotation in the structural mass frame. All
  physical nodes participate in the residual check, with zero reactions.
  Pure rigid free fall has no deforming load. The restrained CalculiX
  cross-check is unavailable for this mode.
- [ ] Correlate the distributed fixtures and loads against test data.
  This calculation excludes aerodynamic trim, finite motion, initial
  spin, rotary inertia of the lumped equipment and impact dynamics.
  A gear force is prescribed explicitly or obtained as a support reaction.
  An event label does not generate a time history.

## Local convergence study (K)

Start with a solved assembly. On **Strength**, set the change limit and
apply any edited yield limits. Isolate the member in the viewer or use
**All structural members** for the highest eligible peak. Cylindrical
spar and pin stock use a different mesher. To check the material around
a pin, select the drilled member. For a wing root, use the existing root
sizing field in the baseline. Retain a through-wall probe for a skin.

- [x] Open **Mesh**. Choose a review radius and two successively smaller
  sizes below the global size, in mm. The radius must span at least one
  first size and at most 18 final sizes. Choose **Refine and compare two
  more meshes** and pick an output directory outside the original study.
- [x] Keep the reviewed STEP, installation, loading, pressure packets,
  element order and other mesh controls fixed. Centre both spherical
  fields on the original peak cell centroid. Each step rebuilds the
  assembly and solves it again. The original study stays unchanged.
- [x] Open the finest result automatically. Inspect **Mesh mean ratio**
  and **Median edge** in the viewer. Compare the original, intermediate
  and fine rows above the standard report. Both changes are relative to
  the finer result. A zero denominator needs review. The displacement
  check uses the vector interpolated at the original point, including
  midside nodes for C3D10. The displayed value is its magnitude.
- [x] Check cell counts, median edge, minimum mean ratio and sampled
  volume. The spherical selection includes cells by centroid. Stress
  values are the peak and volume-weighted RMS of cell maxima. A rising
  peak with excessive final change but stable final RMS flags a possible
  singularity. Inspect clamp edges, load footprints and sharp corners.
  Check the volume change before interpreting the stress trend. A mean
  ratio below 0.1 flags shape for review.
- [ ] Demonstrate convergence on the aircraft regions of interest and
  correlate with test data. Two refinements can still leave large changes.
  Members outside the selected region can show **No cell increase**.
  Local checks cannot establish stability of all members.

The new series directory contains both solved studies and
`comparison.json`. Save a strength review separately to keep its limits.
Reopen the finest study and use **Check 3 meshes** with the baseline
and intermediate studies to rebuild the member checks. The local table
uses the limit captured at launch. To study another peak, reopen the
baseline. To remove a retained local field on a new preview, clear
**Keep this local field** on **Mesh**.

### Right wing skin check on the retained 59-member aircraft

The original 14 mm study had a peak on Wing.Right.Skin near
(799.206, 81.652, 49.327) mm. Reusing that point and a 12 mm radius
on all three **global** meshes gives the following local observations.
The inputs and assumptions are those of the combined WILLOW check.

| Global size | Cells in region | Median edge | Point displacement | RMS | Regional peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| 14 mm | 312 | 4.599 mm | 0.01238 mm | 1.668 MPa | 74.35 MPa |
| 12 mm | 351 | 4.410 mm | 0.01201 mm | 1.329 MPa | 59.85 MPa |
| 10 mm | 357 | 4.409 mm | 0.01131 mm | 1.262 MPa | 28.89 MPa |

The final global refinement barely reduced the local median edge.
The final displacement vector change was 12.15% and the RMS change
was 5.35%. Both exceed 5%. The 40.96 MPa aircraft peak reported for
the 10 mm study above is on the fuselage, outside this review region.

The automatic series started again from the 14 mm baseline above and
changed only the right wing skin sizing field. Both new studies used
the same STEP revision and WHISPER pressure packet. The observed median
edge can differ from the requested target.

| Local target | Total cells | Cells in region | Median edge | Point displacement | RMS | Regional peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 377,237 | 312 | 4.599 mm | 0.01238 mm | 1.668 MPa | 74.35 MPa |
| 3 mm | 378,632 | 914 | 3.237 mm | 0.01251 mm | 1.171 MPa | 6.55 MPa |
| 1.5 mm | 384,363 | 4,714 | 1.938 mm | 0.01243 mm | 1.515 MPa | 50.01 MPa |

The displacement vector changes of 4.15% and 0.91% both met the 5%
limit. The last RMS and peak changes of 22.69% and 86.90% exceeded it,
even with a final sampled volume change of only 0.58%. The peak changed
direction between steps. This result leaves local stress unresolved.
Inspect the joint footprints, through-wall resolution and load mapping
before relying on a numerical margin. These runs use illustrative inputs.

## Wing-root transfer and peak diagnostics (L)

In **Joints**, enable connection review. For a reduced HELIX adhesive
patch, **Root footprint cap** accepts a radius up to 25 mm. Leave it
empty to reproduce the original point transfer. Use the denser HELIX
distributed adhesive data separately when available.

- [x] Preserve each root sample's stiffness and centroid. The smaller of
  the cap and the equivalent circular radius of the represented net area
  sets the averaging distance. The interpolation samples three equal-area
  annuli in the plane normal to the HELIX span axis. It removes opposite
  pairs if either point falls inside a drilled cylinder. The transpose of
  that interpolation returns forces to the nodes. The transfer checks
  force and moment reproduction.
- [x] Read the actual radius range and excluded pair count on the preview.
  **Mesh** local refinement reports each regional peak centre and the top
  three connector contributions at its nodes. Each norm is the square root
  of the sum of the squared nodal force components. Equal and opposite
  nodal loads can therefore have a large norm and zero net resultant.
  These loads help locate the source of a hotspot. They cannot assign
  fractions of the stress to individual connections.
- [ ] Check the spread against the manufactured joint and repeat with
  measured properties. The disk is an assumed interpolation footprint.
  It may cross an edge or an unmodeled opening. It does not reconstruct
  a bond surface or change the adhesive modulus. Do not select a radius
  to reduce a reported stress.

Choose **Continue at the captured point** on a reopened refined mesh
to run two smaller targets. The member, original location and radius
remain fixed, even when a different component is selected. Choose
two decreasing sizes below the current target. Reopen the original
baseline to select a different site.

As an illustrative sensitivity check, the 59-member combined case
was solved on the same three retained meshes with the original WHISPER
field and an assumed 8 mm cap on both roots. In the same 12 mm wing
region, peaks were 37.50, 4.55 and 4.43 MPa. The last peak change
was 2.74% and the last RMS change was 3.21%. The first step still
failed both stress checks. The strong response to the assumed load
spread makes the joint a priority for physical validation.

### Follow-up on the fixed right wing region

A 1 mm target continued the 8 mm footprint comparison at the same
location on the same 59-member model and retained WHISPER load.

| Target | Cells in sphere | Displacement | RMS stress | Peak stress |
| --- | ---: | ---: | ---: | ---: |
| 3 mm | 914 | 0.012482 mm | 0.782 MPa | 4.548 MPa |
| 1.5 mm | 4,714 | 0.012469 mm | 0.808 MPa | 4.427 MPa |
| 1 mm | 15,479 | 0.012455 mm | 0.847 MPa | 5.440 MPa |

The final change was 0.15% for displacement, 4.64% for RMS and
18.62% for peak stress. Displacement and RMS passed the last two
5% checks. Peak stress remains unresolved. At the finest peak cell,
the adhesive contributed 11.72 N of nodal force norm versus 0.019 N
from the nearby assumed spar seat. Confirm the actual bond surface,
thickness and support distribution before using this peak for sizing.

## Clearance contact trial (M)

On **Joints**, enable distributed bearing. Preview, solve and use
**Verify** followed by **Clearance contact trial**. The worker reconstructs
the original load and mesh, checks the linear solution and factors the
coupled structure with the existing floating pin coordinates. The report
compares the two displacement and member stress results. The original
linear study, strength margins and viewport remain unchanged.

- [x] Use the HELIX machined and pin diameters to compute radial clearance.
  The wall can separate. Inward motion must close the gap before producing
  compression. The axial retention bed remains linear. Each floating pin
  has three translations and two tilt coordinates. The trial reports
  active wall area, radial gap and maximum compressive pressure per member.
- [x] Compare against a closed-form symmetric squeeze, an open gap and a
  partial-contact case. Bound the radial slack variables and solve for the
  coupled equilibrium with a single sparse factorization. Check the actual
  compression-only law independently of the optimizer, including auxiliary
  coordinates, total force and total moment. Failed iterations leave the
  linear study intact.
- [ ] Calibrate contact stiffness and correlate local pressure against
  measured specimens. The trial uses small motion, frictionless radial
  contact, no initial pin eccentricity and no preload-induced shear.
  Preload and friction on the linear review remain demand checks.
  Physical supports and at most 260,000 structural nodes are required.
  A free-flight result cannot be reused as a restrained contact trial.

### Contact acceptance example

The restrained 60-member assembly in the moving mount example uses
six fasteners with 0.1 mm radial gaps. Its maximum displacement changed
from 0.08013 mm in the bilateral model to 0.20333 mm in the clearance
trial. All six pins had partial contact. The trial took 87 projection
steps. The full free-coordinate relative residual was 5.78e-8.
Relative force and moment errors were below 1.1e-10. These values
describe this illustrative static case, including the assembled gaps,
and do not establish agreement with hardware.

## Joint stiffness comparison (N)

Select **Verify**, then **Compare joint coupon CSV** on the solved
installed assembly. Choose a force error limit explicitly. Use a UTF-8
CSV with this exact header.

```csv
joint,source,specimen,set,displacement_mm,force_n
```

- [x] Match one exact connector label from the report. Give the test
  record and revision under source. Use different specimen IDs for
  `fit` and `check`. Include at least three strictly increasing, positive
  displacement points per specimen with nondecreasing positive force.
  A zeroed origin is optional. Use one repeatable loading segment.
- [x] Fit the force versus displacement slope through the origin on
  the fitting data only. Compare both that slope and the configured
  scalar stiffness against every independent check point within the
  fitted travel range. Report maximum absolute relative force error by
  specimen and retain the input digest in the comparison. Only the
  configured stiffness determines the displayed agreement. Reviewing a
  coupon never overwrites the solved study.
- [ ] Provide measured coupons that match the modeled geometry, fixture,
  temperature, loading direction and relative travel. A bond requires
  equivalent total contact area and thickness. A nominal fastener stiffness
  represents the corresponding restrained translation, with tilt held
  fixed. A complete joint's force curve cannot be assigned to one fastener.
  The comparison does not fit gap, preload, slip, damage or nonlinear
  behavior. The automated tests use manufactured data only.

## Structural service regions

In HELIX Assembly review, place a Hatch or Opening through one wall. Set
the seam per side. Leave the rim field blank for an unreinforced wall or
enter a signed axis, width and depth such as `-Z 4 0.6` in mm. This grows
an integral strip by 0.6 mm in negative Z around a 4 mm band. The axis is
in aircraft coordinates. Check the direction and the section view. Depth
must be less than the wall interval along the chosen axis. This model uses
the skin material throughout, with no separate adhesive layer.

Apply and export a connected STEP kit. HELIX checks the full cutter and rim
envelope against installed structural members and fastener sites. Move
conflicting regions or change the physical layout. HELIX omits the pre-cut
integral STEP variants for these kits. The structural solids, mass properties,
drawings and mesh use the revised geometry. Review the fit separately for
equipment and engines. The CFD exterior is a separate export. Only apply
pressure evidence appropriate to the exposed surfaces in this configuration.

A hatch begins with the parent skin material. Review that card and the
proposed distributed locked seat on its parent. Set search range and total
stiffness for the intended attachment. Check the seat samples and refine the
mesh near the seam. No individual latch, hinge motion or bearing failure is
inferred. An Opening leaves a void and adds no panel or seat.

## Model and evidence

The STEP envelope pins the design, plan and installation digest. The latter
covers each single-solid STEP, receiving body, contact area samples and hole
schedules. The kit copy, preview, SI nodes, zero-based cells and case digest
live under `installed-*`. The `solution` directory holds `report.json`,
`displacement.npy` (metres) and `von-mises.npy` (Pa). Retain the whole directory.

Gmsh 4.15.2 meshes the separate installed solids without merging coincident
nodes. Straight cylindrical stock uses a conforming axial tetrahedral sweep
after its STEP cylinder and end caps are verified. Each part must have one
connected mesh, positive cell volumes and a volume discrepancy below 3%.
The worker allows 260,000 corner nodes and 800,000 tetrahedra. Quadratic
meshes may contain up to 1.4 million nodes including midpoints. Install
the ANVIL workbench3d dependencies. The default solver uses SciPy SuperLU.
For large C3D10 solves select an Intel oneMKL runtime on **Mesh**.

The small-strain model uses one isotropic material per solid. The connector
operator reproduces rigid translation and rotation across dissimilar
meshes. Effective bond stiffness is modulus times net area divided by
nominal bond thickness, applied in three directions and weighted across the
trimmed contact. Each fastener distributes its stiffness around a four-point
ring. A backing fitting adds a second interface at the recorded bore entry.
Seats use distributed translation springs at nearby nodes. The restraint
graph, positive stiffness, free residual, force and moment balance are checked
before publication. The relative residual and equilibrium limits are 1e-5.

These connector laws exclude bolt preload, friction, bearing failure, contact
opening, release of a hinge axis and adhesive failure. Local stresses at
supports, spring sites and sharp edges can be mesh-sensitive. Linear solid
elements can be overly stiff in thin bending. Review through-thickness
resolution and demonstrate convergence before using results for design.

## Combined WHISPER flight

1. Save the fitted design and export its STEP kit. Export the same revision's
   **external CFD solid** from HELIX. Mesh the exterior in metres for WHISPER.
   Confirm X aft, Y right, Z up, a common origin and the same control positions.
   Do not include ribs, spars or cavity surfaces in the fluid wall.
2. Complete a steady SI Euler run in WHISPER. In **HELIX installed assembly**,
   configure the mechanical case, then choose **WHISPER** and **Include steady
   wall pressure**. Browse to the retained run, completed capsule or exported
   pressure bundle. ANVIL needs the matching WHISPER package in its environment.
3. Enter the wall marker names separated by commas and the opposing absolute
   pressure in Pa. For a bundle, match its first marker and opposing pressure.
   ANVIL recovers extra markers from the same retained run, checks WHISPER's
   standard quality criteria and rejects repeated triangles. An empty receiving
   list requires coverage on every skin and moving surface. For a partial study,
   name only the intended exposed parts. A coverage count confirms at least
   one sample per selected part. Check the actual areas and offsets as well.
4. Confirm the assumptions under **Study** and preview. Inspect pressure
   minus opposing pressure on the first wall, the reports for all markers,
   the mechanical loads and the combined force and moment. The initial distance
   limit is 0.5 mm and the minimum dot product of outward normals is 0.5.
   An unmatched site blocks the entire preview. Inspect gaps and registration
   before changing either limit. A wide search can select the wrong member.
5. Solve the reviewed preview. Keep the nested `pressure` folder with the
   study. **Reopen** verifies the original evidence, repeats the mapping and
   restores the materials, attachments and loads to the form. Review changes
   before creating another study. Multiple-support cases retain the full list
   in the report. The editor requires a new single support for a new preview
   of such a case. **Compare mesh** also checks the pressure packet identities.

Positive differential pressure acts inward. ANVIL uses three quadrature
sites per wall triangle for C3D4 and seven for C3D10. It distributes force
using the matching face functions on the closest compatible triangle. A local
affine correction on the same member carries the offset couple. The worker
checks against analytical force and moment integrals and a virtual work
probe. Relative errors must be at most 1e-9. The force scale sums local
magnitudes to remain meaningful when opposing pressures cancel. The moment
scale also uses the assembly diagonal. The study combines pressure, gravity,
negative frame acceleration and assigned member loads. It omits wall shear,
transients and feedback of deformation to the flow.

### Worked WILLOW verification

The installed and CFD exports used byte-identical HELIX project inputs.
The model has 59 parts, 134 measured nominal contacts and 12 additional
locked seat pairs. All nodes of Frame.03 were fixed. Seven density-only cards
kept their density with assumed E of 70 GPa and Poisson ratio of 0.30.
The example used a 100 MPa effective bond modulus, 10 MN/m per fastener and
100 MN/m per seat pair. These are illustrative static test conditions.

The first higher-order run failed WHISPER's convergence checks and was
excluded. SU2 8.5.0 steady first-order Euler at Mach 0.25, incidence 2 degrees,
288.15 K and 101325 Pa passed the standard criteria after 1151 iterations.
With 101325 Pa opposing pressure, the aircraft wall contributed
(53.2695, -8.2137, 723.8598) N and (5.0500, -814.3121, -8.0103) N m about
the installed origin. All 85,458 sites from 28,486 triangles reached the
seven exposed bodies. Both meshes had relative force, moment and virtual
work errors below 1e-13. The example allowed up to 5 mm of separation.
Reassess this allowance for each discretization and geometry.

Gravity was (0, 0, -9.80665) m/s². Combined studies also used a frame
acceleration of (0.5, 0, 2) m/s². The meshed structural mass varied from
22.031 to 22.055 kg. The largest part volume discrepancy was 1.64%.

| Target | Tetrahedra | Max / RMS gap (mm) | Gravity reaction Z (N) | Combined reaction Z (N) | Combined peak displacement (mm) | Combined peak von Mises (MPa) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 14 mm | 377,237 | 4.768 / 0.295 | +216.048 | -463.750 | 0.656 | 85.05 |
| 10 mm | 479,357 | 4.531 / 0.326 | +216.287 | -463.462 | 0.896 | 48.56 |

Relative to the finer result, maximum displacement changed by 26.8% and
peak stress by 75.1%. The reactions balance, but the local response remains
mesh-sensitive. Check joint stiffness and restraint realism, local load
placement, thin-wall resolution and flow accuracy before using these values
in design. This exercise verifies the transfer and replay for a single
restrained load case. It does not establish flight trim, allowable stress
or mesh independence.
