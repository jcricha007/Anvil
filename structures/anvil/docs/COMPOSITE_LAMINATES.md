# Composite laminate sections

ANVIL now authors explicit orthotropic ply materials and through-thickness
stacks, computes coupled membrane/bending response, and recovers local ply-face
strains/stresses. This is a local constitutive section calculation. It does not
assign a laminate to the existing isotropic solid or shell solver.

## Inputs and conventions

- Each material card supplies E1, E2, G12 and nu12, a name and evidence/source
  label. Positive definite plane-stress compliance is required. Density is
  optional; areal mass remains unknown if any used card omits it.
- Up to 256 plies reference up to 32 material cards. Each ply has an explicit
  thickness and angle. Hybrid materials and unequal thicknesses are supported.
- The first ply occupies the negative-z side; the last occupies positive z.
  The section midplane is z=0. Positive angle rotates the material fiber axis
  from section x toward y about +z.
- Inputs Nx, Ny, Nxy are force per width [N/m]. Mx, My, Mxy are moment per width
  [N m/m, or N]. The convention is epsilon(z)=epsilon0+z*kappa; the shear
  component is engineering gamma_xy, and twisting curvature uses the same
  engineering convention.

The editor displays material stiffness in GPa and thickness in mm. The saved
request and all calculations use SI. The example constants are illustrative,
not a qualified commercial material card. No allowables or strength margins are
invented from elastic properties.

## Author, calculate and retain

The dialog is `anvil.composite_laminate_ui.LaminateSectionDialog`. Edit material
cards, add/remove/reorder plies, enter six section resultants and calculate.
Results show A [N/m], B [N], D [N m], midplane strains, curvatures, energy and
both faces of every ply in global and material coordinates. A nonzero B is
retained, so unsymmetric membrane/bending coupling is not silently removed.

**Save section** writes a versioned editable request. **Save analysis** writes a
new `laminate-*` archive containing request, response and checksummed completion
record. **Open analysis** and ply CSV export recompute the response from retained
inputs; editing a result and updating its hash does not bypass replay. These
archives explicitly state `native_solver_executed: false` because the section
response is computed by the laminate constitutive solver.

The dialog keeps its bounded plain-text editor document in
`parent._anvil_tool_documents['laminate']`. The native SKYFALL snapshot layer can
persist it through `validate_laminate_document`. Incomplete numeric entries are
retained as text, with an invalid-draft notice; they cannot run or be saved as a
checked request. Every edit invalidates displayed analysis/export eligibility.
Opening this tool does not replace the active structural mesh, case or result.

The editable [example section](../examples/composite-laminate-section.json) can
also run headlessly:

```powershell
python -m anvil.composite_laminates examples/composite-laminate-section.json --output runs
```

## COREWEAVE handoff

**Import COREWEAVE candidate** accepts an existing flat-study input, validates
it with COREWEAVE, and asks for its zone and membrane load case. It converts the
explicit candidate stack and elastic card to SI and checks agreement of A/B/D
between the two implementations. Original UTF-8 source bytes, source hash, zone
and case IDs remain in the imported request.

The imported origin is historical provenance. Subsequent edits are independently
identified by the current request hash and do not claim to be the unchanged
COREWEAVE candidate. COREWEAVE must be installed for import; reopening an ANVIL
section requires only ANVIL. This flat-study action accepts only flat JSON.

### Saved planar zones

Install this checkout's `software/coreweave` into the ANVIL Python runtime.
In **Studies → Composite laminate sections**, choose **Import COREWEAVE zone**.
Select a saved `.cwgeom` copy and one scheduled planar zone. For a synthetic
exercise use `software/coreweave/examples/planar_skin.cwgeom` and choose **Skin**.
Inspect the axes, stack and material revisions, then enter 1000, 0, -50, 0, 1, 0
in field order and choose **Calculate**. The Tab zone demonstrates refusal of
an incomplete setup. Use **Save analysis** to retain the result and **Open
analysis** to replay it. Use the section name to identify the load case.

All six fields start blank. Enter signed Nx, Ny and Nxy in N/m and Mx, My
and Mxy in N, including explicit zeros. These are components in the displayed
local x and y frame. The three displayed axis vectors use global coordinates.
The midplane is z=0. The first ply is on the negative side. Angles turn from
x toward y about +z. This action never derives loads from pressure or starts
a shell analysis.

Import requires a saved local frame and explicit elastic constants for each
ply. Sandwich cores, density-only materials, stacks thicker than 1 m and more
than 32 material revisions are rejected. The retained section is limited to
512 KiB. It includes ordered source ply IDs, local axes, SI values, selected
faces and nominal area, available provenance and the original project,
geometry and schedule digests. The original display mesh stays in Coreweave.
A saved section can be edited or replayed without that project. Reimport a
new copy to use later design changes. No live freshness check is implied.

## Numerical verification

The six-by-six solve scales curvature by total thickness before checking
conditioning. Nonpositive, singular or ill-conditioned systems are rejected.
Two-point Gauss integration separately recovers membrane resultants, moments
and strain energy from ply stresses, with a 1e-9 relative acceptance tolerance.
This check does not reuse assembled A/B/D multiplication.

Twenty automated tests passed on Windows, including real Qt authoring, stale
result clearing and incomplete draft restoration. Benchmarks include isotropic
membrane/bending closed forms; a 30-degree orthotropic single ply; published
unsymmetric 0/90 A/B/D and compliance; stack reversal, symmetric balance,
thickness scaling, invalid properties, cancellation, hostile archive edits and
COREWEAVE candidate transfer. Published rounded values use their stated precision;
independent tensor and isotropic checks use tighter numerical tolerances.

Fresh CalculiX 2.23 runs independently checked homogeneous orthotropic membrane
response at 0, 30 and 90 degrees, with combined Nx/Ny/Nxy loading. A fully
integrated C3D8 fixture uses explicitly declared out-of-plane constants and
minimal rigid-body restraints. Affine displacement recovery and global stress
checks are required in addition to agreement with the section solver (1e-5
relative tolerance). Retained evidence on the validation PC:
`C:/workspace/anvil-composite-native-validation/laminate-native-woxmyugo`.

Reproduce those native checks with:

```powershell
python -m anvil.composite_laminate_native --calculix <ccx-2.23.exe> --output <new-output-folder>
```

This native benchmark does not qualify a layered-shell bending adapter. Thin
plate assumptions, perfect ply bonding and small elastic strains remain
required. Transverse shear, interlaminar stress/delamination, thermal/moisture
strain, buckling, ply failure, damage progression and aircraft strength remain
outside this section solver.

## Primary references

- [Roylance, MIT: Laminated Composite Plates](https://ocw.mit.edu/courses/3-11-mechanics-of-materials-fall-1999/f193c908ec10d95c0bc67c904b65397a_MIT3_11F99_laminates.pdf),
  equations 10–25 and Examples 1–2: engineering shear transformation and
  laminate section stiffness. The published 0/90 example is length-scaled for
  the test; its A/B/D blocks scale with thickness, thickness squared and cubed.
- [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf), *ELASTIC,
  *ORIENTATION and *EL PRINT: native orthotropic material and output conventions.

These are implementation/benchmark references, not material qualification data.
