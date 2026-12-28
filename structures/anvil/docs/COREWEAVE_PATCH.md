# Apply a checked planar patch

In Composite laminate sections import a Coreweave zone. Choose **Map shell
loads**, confirm the same saved geometry file, select an independently replayable
airframe shell run directory and enter its exact patch name. Confirm that both
models use the same global axes and origin. The only supported transform is
identity with Coreweave mm converted to Anvil metres. No nearest-face matching
is performed.

The dialog reports coverage, component extrema and coherent six-component
vectors. Choose one station or the explicit area average. Every element has
nine in-plane stations in s-major, r-minor Gauss order. The three through
points contribute to local N and signed midplane M. The average can hide
peaks. Keep the shell archive to regenerate the field. The selected request
retains the mesh, field and run identities, patch, selection and original
resultants. Load edits are reported separately.

One flat constant-thickness patch must exactly cover one zone in both
directions. Positive directors, straight edges, centered midsides, convex
elements, coplanarity within 10 nm and relative area agreement within 1e-8
are required. Split large patches if more than 100,000 candidate intersections
would need review. Manual loads remain available. The isotropic shell field
is a historical one-way load study. Stiffness changes can redistribute loads.
