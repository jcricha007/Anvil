# Recorded bonded assembly native evidence

`two_material` is a fresh ANVIL 0.25.0 / Gmsh 4.15.2 / CalculiX 2.23 run,
generated 2026-10-30 UTC (2026-10-29 America/New_York) by the coarse case in
`anvil.assembly_acceptance.assembly_acceptance`. It contains 194 conforming C3D10
elements in two serial boxes, with E=70/210 GPa, nu=0, a 20×20 mm cross section,
40/60 mm lengths and a 1,000 N tensile end force.

Official executable: https://www.dhondt.de/ccx_2.23.tar.bz2

Executable SHA-256:
`31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.

Request SHA-256:
`054e6c3e1621828a2418a757d3aae05e318b2a2b1d89a8941f74e671f7578baa`.

Native text files are unchanged. Derived JSON is minified to reduce fixture size;
the complete `run.json` inventory reflects those exact bytes. Reopening reparses
the native files and independently recomputes the material, energy, equilibrium,
per-body and bond-force checks. No solver is launched by fixture tests.

The ANVIL `.gitattributes` file preserves LF line endings for this evidence,
including when Windows Git has `core.autocrlf=true`.

The axial reference is `u=2.142857142857143e-6 m`; the native reported value is
`2.142857e-6 m`. The first bond transfers +1,000 N onto the left body and −1,000 N
onto the right body. Materials with nu=0 are verification inputs, not an
engineering material recommendation. Fresh local runtime qualification is separate:
`python -m anvil acceptance-assemblies --require-native --output runs`.
