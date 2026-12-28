# Checked 3D interface transfer

`anvil.interface_transfer` supplies a reusable sparse displacement operator for
explicitly admitted nonmatching 3D interfaces, including curved surfaces. Its
transpose transfers **integrated nodal forces**, preserving virtual work. It does
not integrate CFD pressure, solve either participant, qualify an FSI result,
replace the existing planar operator, or assume every pair of meshes is usable.

## Contract and use

Create an `InterfaceSurface` for each participant. `points_m` are frozen reference
coordinates in metres; `node_ids` are stable nonnegative solver identifiers in the
exact order of every field array. Triangle entries are **local array indices**,
not solver IDs. Both surfaces must declare the same explicit `patch_name` and
`frame`; no inferred frame rotation or unit conversion occurs. Triangle winding
defines normals, with `normal_orientation="outward_solid"` or `"outward_fluid"`.
The latter is reversed internally to compare both participants toward the fluid.

```python
from anvil.interface_transfer import (
    InterfaceSurface, InterfaceTransferOptions, build_interface_transfer,
    write_interface_transfer, read_interface_transfer,
)

# structural_surface and fluid_surface are validated InterfaceSurface objects.
operator = build_interface_transfer(
    structural_surface,
    fluid_surface,
    InterfaceTransferOptions(
        max_distance_m=0.005,
        support_radius_m=0.02,
        max_surface_gap_m=0.0001,
    ),
)
fluid_displacement_m = operator.displacements(structure_displacement_m)
structure_force_n = operator.forces(fluid_nodal_force_n)
audit = operator.audit(structure_displacement_m, fluid_nodal_force_n)
assert audit["passed"]
write_interface_transfer("interface-transfer.json", operator)  # no overwrite
rechecked_operator = read_interface_transfer("interface-transfer.json")
```

These example distances are not universal recommendations. The caller chooses
coverage tolerances from the geometry and discretization. Omitting options admits
only coincident positions, matched geometrically even when IDs/order differ.
Coincident rows use a one-hot operator; distinct source points closer than the
coincidence tolerance are rejected as ambiguous.

## Method and admission

Each noncoincident row uses a bounded, normal-compatible, shortest-edge-path
neighborhood starting at the nearest structural vertex. This prevents a spatial
nearest-neighbor search from jumping across nearby disconnected or folded sheets.
Both complete patches must be connected, consistently oriented, edge-manifold
and vertex-manifold; disconnected parts and pinched fans require separate named
patches. An operator does not identify physical components or resolve contacts.
The caller must select the correct corresponding physical patch. Only target
coverage is required: a target subpatch can cover part of a larger source patch.

The row minimizes a positive Gaussian-weighted quadratic coefficient norm subject
to reproduction of constant and Cartesian affine fields. This constrained MLS
construction follows the polynomial reproduction formulation in
[Levin (1998), section 2](https://www.cs.jhu.edu/~misha/Fall13b/Papers/Levin98.pdf).
ANVIL uses a centered, dimensionless SVD, including a rank-three affine system for
planar support only if the target also lies in that affine plane. A curved local
support generally has rank four. The method does not project an off-plane target
onto a plane to conceal a missing moment arm.

Admission checks include nearest-node distance, distance to the local triangulated
surface, support radius, normal angle, retained condition number, affine residual,
and the sum of absolute interpolation weights. Negative weights can occur on
curved nonmatching meshes; the default L1 bound is 2.0, limiting extrapolation.
They do not provide positivity or monotonicity of a pressure field. A wider
support can help rank but cannot be silently substituted for the requested bound.

Each surface is limited to 20,000 nodes and 40,000 triangles, each vertex to 128
incident triangles, each row to 4--64 candidate neighbors (default 32), and the
whole operator to a conservative allocation budget of 640,000 nonzeros. The local
topology walk stops at 1,024 visited nodes. SciPy is loaded lazily from the existing
`coupling` optional dependency; no global dense matrix is allocated.

## What conservation establishes

For fixed reference coordinates, the admitted matrix satisfies

\[
H\mathbf{1}=\mathbf{1},\qquad H X_s=X_f,\qquad
u_f=H u_s,\qquad f_s=H^T f_f.
\]

The first two identities reproduce rigid translations/rotations and conserve
resultant force and moment; the transpose relation gives equal virtual work.
The audit independently recomputes force sums, moments about a declared origin,
and work from the transferred fields. It also checks moments on coordinates
`X_s + u_s` and `X_f + u_f`. If a native fluid mesh moves differently from `H u_s`,
that current-geometry audit does not establish conservation on its actual mesh.
The native adapter must separately check prescribed and realized wall motion.

The distinction between intensive pressure and extensive force matches the
[preCICE mapping documentation](https://precice.org/configuration-mapping).
Only forces already integrated with a declared pressure/shear sign and area may
enter `forces()`. Neither geometric interpolation nor algebraic work preservation
establishes a correct CFD boundary condition, local stress, nonlinear structural
response, time integration, aerodynamic stability, or physical coupled solution.
Every proof and audit therefore records `physical_qualification: false`.

## Evidence and verification

The proof includes input, options and operator SHA-256 fingerprints; per-row
distance, gap, rank, conditioning and weight-L1 results; and assembled partition
and coordinate reproduction errors. Public matrix/metadata properties return
copies. The JSON writer exclusively creates a new file, and the bounded reader
rejects linked/reparse paths, duplicate JSON keys and files changed while read.
The reader rebuilds every matrix row from the recorded surfaces/options and
compares the complete canonical result. Rehashing changed weights or proofs does
not admit them. Hashes establish consistency, not authorship of the input meshes.
Replay is intentionally exact: a numerical environment that changes floating
results must explicitly rebuild a new operator instead of relabeling old evidence.

`tests/test_interface_transfer.py` verifies permuted coincident nodes, opposite
domain-normal conventions, affine fields and rigid motion on rotated planar and
curved nonmatching surfaces, independently computed force/moment/work sums,
non-affine analytic-field improvement under three source refinements, separate
nearby banks connected at a distant end, invalid topology/rank/gaps/extrapolation,
and altered-but-rehashed evidence rejection. Those tests qualify the transfer
algebra and bounded interpolation examples; coupled solver qualification belongs
to the native workflow using this operator.
