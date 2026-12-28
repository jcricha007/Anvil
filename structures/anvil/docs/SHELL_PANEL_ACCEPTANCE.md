# Thin shell panel authoring and native acceptance

Validated December 9, 2026. ANVIL can now author and solve a planar, isotropic
skin, rib or spar **panel** with a physical thickness instead of filling its
outer mold line. The structural role is descriptive: it does not create joints
between separate panels or infer an aircraft's internal structure.

## Workflow

The modal **Shell panels** tool authors a rectangular midsurface with dimensions,
origin, orthogonal length/width directions, mesh counts, thickness, E and nu.
It clamps all six shell DOFs along the length-origin edge. A vector tip load is
distributed consistently along the opposite edge. Positive uniform pressure
acts opposite the normal given by length direction cross width direction.
The preview labels its midsurface and does not imply a filled solid.

Save/open drafts, export a CalculiX input, run the native analysis, or replay an
existing shell run. Result fields include displacement and each element's peak
unaveraged integration-point von Mises stress. The deformation multiplier is
explicit. No thickness-averaged shell stress is substituted for bending stress.
The main C3D10 structural model and its WHISPER/SKYFALL linkage stay unchanged.

The tool keeps its bounded plain-JSON draft under the parent workspace's
`_anvil_tool_documents['shell']`. Invalid or incomplete numeric text is preserved
as a draft, while solving/exporting requires a valid physical case. This key is
available to SKYFALL's optional tool-document snapshot contract; result paths are
not passed off as portable solver evidence. Saved standalone draft files can be
opened independently. The example is [shell-panel.json](../examples/shell-panel.json).

CLI execution and replay are also available:

```powershell
python -m anvil.shell_native --draft structures/anvil/examples/shell-panel.json --calculix <ccx_static.exe> --output runs
python -m anvil.shell_native --inspect <retained-shell-run>
```

## Contract and verification

The SI `ShellCase` uses connected, conforming S8 quadrilaterals with straight
midside geometry, consistent normals, no overlapping cells and one plane.
The case rejects disconnected/nonmanifold cells, invalid midsides/Jacobians,
unreferenced/duplicate nodes, and unsupported thickness/span ratios. Limits are
20,000 original nodes and 5,000 S8 elements. This is not a curved-shell importer.

CalculiX 2.23 expands S8 to fully integrated C3D20 elements. ANVIL retains that
3D native evidence and all 27 integration-point stress/strain/energy values per
element. Independent replay checks the following:

- Deck identity, native version/execution evidence, file hashes and bounded inputs.
- Expanded geometry and thickness against the authored midsurface.
- Original DAT displacement against expanded FRD thickness averages: Simpson
  weights at corners and upper/lower averages at midsides.
- Original DAT force against the sum of its owned expanded nodes.
- Total force/moment balance, free-node applied forces, and clamped translations.
- Independent C3D20 stress integration against native nodal forces, linear elastic
  constitutive behavior, displacement-derived strains, strain energy/work and
  native pointwise energy density.
- Maximum displacement/span <=1% and maximum absolute principal strain <=1%.
  These are small-response gates, not material strength criteria.

Residual acceptance remains 2e-4. Native FRD prints displacement/force at E12.5;
DAT uses E13.6. Thin expanded elements and large canceling through-thickness
forces can amplify this print rounding. Checks propagate componentwise rounding
intervals through the relevant operations and retain both raw residuals and the
propagated bounds. A zero excess means agreement within recorded print precision,
not an exact zero residual. Original-node high-precision DAT force, energy and
constitutive checks provide separate checks. Users should inspect these bounds
when assessing local strain/reaction resolution.

For the nu=0.3 fixture, expanded force magnitudes reach about 419.759 N under
a 0.1 N tip load. The raw expanded-force sum discrepancy is about 0.00147 N;
the propagated component print bound is about 0.00450 N. The original DAT total
force imbalance is 7.02e-7 N. Reporting the raw FRD discrepancy as physical
imbalance would misclassify this result; the raw values remain in the report.

## Native benchmark evidence

All runs use L=0.5 m, b=0.1 m, t=0.002 m and E=70 GPa. The analytical beam-strip
comparisons use nu=0 so anticlastic/Poisson boundary effects do not change the
reference. Constant axial force checks FL/EA; transverse tip force checks
FL^3/(3EI); uniform pressure checks p*b*L^4/(8EI), I=b*t^3/12.

| Case | Tip displacement error |
|---|---:|
| 100 N axial tension, 4 elements along length | 0.000012% |
| 0.1 N transverse load, 4 elements | 1.5583% |
| 0.1 N transverse load, 8 elements | 0.3856% |
| 0.1 N transverse load, 16 elements | 0.0927% |
| 1 Pa pressure, 8 elements | 0.5143% |

Nu=0.3 and a rotated/translated version also passed every acceptance check;
their tip displacements agree to 8.37e-7 relative. Native result archives were
reopened independently after each solve. Reproduce all seven runs with:

```powershell
python structures/anvil/scripts/validate_shell_panels.py --calculix <ccx_static.exe> --output runs
```

The local regression selection passed **27 tests**, including two fresh native
Poisson-ratio cases, rehashed derived-result tampering, geometry/input refusal,
independent membrane-patch mechanics, a changed unloaded free-node displacement,
and real Qt draft preservation/field rendering/cancellation. The native acceptance
report is retained at
`C:/workspace/anvil-shell-final-native/shell-acceptance-sy1cz0di/acceptance.json`.
A separate real Qt session replayed and displayed the nu=0.3 native archive at
`C:/workspace/anvil-shell-ui-native`, while preserving the active solid model
and its linked-mesh identity.
Linux CI runs pure contract/replay mathematics; native CalculiX and Qt acceptance
remain explicit optional tests rather than silently assumed capabilities.

## Scope remaining

This establishes a checked single-panel shell workflow. Joined skin/rib/spar
assemblies, curved surfaces, layered orthotropic native shells, imported CFD
pressure fields, shell buckling/nonlinearity/contact, and full-aircraft
convergence/strength studies remain separate qualification tasks. Laminate
section authoring is a separate tool; this adapter never replaces a laminate's
coupled membrane/bending stiffness with an equivalent isotropic material.

Reference: [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf), sections
6.2.4 and 6.2.14 (C3D20 and S8), and the native output keyword descriptions.
