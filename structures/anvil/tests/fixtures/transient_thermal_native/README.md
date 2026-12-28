# Compact transient thermal native fixture

`compact-study.zip` contains three **real Elmer 26.2** HeatSolveVec runs with
2/4/8 backward-Euler steps, one common 401-node / 180-tetrahedron mesh, two
materials, sustained left-body heating and right-end convection. It spans
0–10 seconds. It is deliberately smaller than the 200-second user examples.

Generated on Linux from Elmer source commit
`ab1ecf1b846f5f4e577434e6195153e3581304ed`, with GCC/GFortran 14.2 and the
unmodified standard solver modules. Executable SHA-256:
`af3b0bdfa1590d412f0c1e1760f37da87e92771720df650aa1a4b2b7d66e7224`.
The capture used the 034 source before its package metadata changed from
0.33.0 to 0.34.0; the retained reports preserve that original identity.

The original mesh recipe, native inputs/logs, raw Float64 VTU time fields,
PVD time collections, derived results, checks and parent/child manifests are
retained. Files are reconstructed from native fields during tests; no synthetic
native output is used. Final-pair nodal change is 0.00701913 K and relative
energy change is 0.00102092%, meeting the fixture's 0.1 K / 1% criteria.

The fixture supports portable replay, mutation tests and desktop review. It
does not replace fresh Windows native acceptance or provide general transient
thermal validation for arbitrary materials and geometries.
