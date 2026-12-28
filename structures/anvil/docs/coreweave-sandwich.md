# Experimental bonded sandwich strip

From the repository root with Coreweave and Anvil on the Python path run

```
python -m anvil.coreweave_sandwich software/coreweave/examples/sandwich_strip_demo.json software/coreweave/examples/sandwich_core_demo.json --span-mm 280 --force-n 100 --compression-pa 100000 --interface perfect
```

Use only a flat symmetric uncoupled strip with a centered load on simple
supports, free transverse moment and aligned shear axes or equal shear
moduli. Positive deflection is toward the load. Bonding is perfect. Core
shear is uniform through thickness. Core in-plane stiffness is neglected.
A second, independent uniform platen load compresses the core. Its
shortening is reported separately. No indentation is added to bending.
The reported opposite interface tractions act on the core, with shear
given on the left half-span. This is an ideal force-balance check. It
does not resolve peel or bondline stress.

## Acceptance bounds and references

Use the synthetic 40 mm wide strip with two 2 mm 125 GPa unidirectional
skins, 12 mm core, 180 and 105 MPa ribbon and cross-ribbon shear moduli,
450 MPa compression modulus. Also test 90° ribbon and 8 mm core.
Compare independently assembled Anvil bending and shear displacements to
the Coreweave three-point formulas P L³/(48 EI) and P L/(4 GA) within
1e-7 relative. Anvil integrates transformed ply stiffness about the
midplane and solves cubic Hermite bending and linear core shear
separately. Each subproblem carries the same force in series.
Check both reactions within 1e-7 of applied load in absolute normalized
error. Compare total displacement to the separate Coreweave reduced
integration Timoshenko model at 16/32/64 elements, requiring a decreasing
error and <0.03% at 64 elements. For pressure p verify shortening p t/E
and equal and opposite tractions. Refuse missing inputs, >1% compression,
span/thickness below ten and deflection above 5% of span.

These are linear benchmark problems with synthetic properties. No curved
sandwich, failure, wrinkling, debonding or manufacture is evaluated.
