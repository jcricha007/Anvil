# Curved pressure transfer

The one-way path accepts nonmatching, connected curved interfaces when the
caller supplies explicit `SurfaceTransferOptions`. Omitting them preserves the
previous exact planar quadratic map, including the preCICE reference contract.

`python -m anvil.cfd_transfer BUNDLE CASE --region skin --surface-options options.json
--preview` reviews loads without running CalculiX. Replace `--preview` with
`--output RUNS --calculix PATH` to capture, solve and replay both solvers' evidence.
Use `--inspect ARCHIVE` to independently reopen the combined result.

Example options (metres, degrees, fractions):

```json
{
  "max_distance_m": 0.001,
  "max_normal_angle_deg": 30,
  "max_relative_area_error": 0.03,
  "max_local_offset_fraction": 0.2
}
```

These values are example tolerances, not automatic acceptance of a particular
aircraft. Surface geometry is a faceted approximation: four triangles through
the true corner/mid-edge nodes of every selected C3D10 exterior face. Pressure
integration uses consistent linear triangle loads. An AABB tree finds the
nearest compatible facet. Barycentric forces receive a minimum-norm local
force-couple correction for accepted offsets. The resulting map conserves force
and moment, and its transpose reproduces rigid translations/rotations and
discrete virtual work. Excessive local force amplification is rejected.

Admission requires unique used points, nondegenerate oriented manifold faces,
one connected interface, matching boundary-loop counts and an area check.
Every vertex and every facet centroid must pass distance/normal checks in both
directions. Projection is additionally limited relative to the receiving
facet's shortest edge. This is sampled coverage, not a proof that arbitrary
sub-facet gaps or self-intersections are absent. CAD/mesh quality checks remain
required. The audit records actual distances, normal angles, area mismatch,
search work, resultant loads and all options; replay recomputes them.

WHISPER pressure extraction retains only owners of the selected boundary
marker instead of a dictionary of every volume face. Explicit limits admit up
to one million fluid cells, 300,000 volume points, 200,000 surface points and
512 MiB of captured CFD evidence. The structural mesh's existing limits remain.
Archive hashes, quality gates, pressure reference and SI/frame requirements
are unchanged. This does not add viscous traction, aircraft two-way FSI,
composite skins or physical validation.

Verification: force from an independently integrated linear pressure gradient
on a closed volume; nonmatching curved facets; offset moment balance; rigid
motion and virtual work; AABB search against brute force; cancellation and
malformed/orientation/coverage rejection. Existing planar and captured-pressure
regressions run alongside these tests.
