# Native forced-response evidence

`compact-study.zip` is an ANVIL-generated, three-child native CalculiX 2.23
mode-count study, recorded on Linux on 2026-11-06 with application 0.35.0. It
contains complete requests, input decks, native outputs, checked fields and
SHA-256 inventories. It is test data, not a solver binary or fabricated output.

- Native executable SHA-256:
  `31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
- Official distribution: https://www.dhondt.de/ov_calcu.htm; manual:
  https://www.dhondt.de/ccx_2.23.pdf.
- Gmsh 4.15.2 box mesh, 0.06 × 0.03 × 0.02 m; 105 nodes, 42 C3D10 elements.
- E = 70 GPa, nu = 0.3, rho = 2700 kg/m³, clamped xmin, +1 N z resultant at xmax.
- 2/4/6 modes, damping ratio 0.02, eight 25-microsecond increments, force factors
  `[0, .25, .5, .75, 1, .75, .5, .25, 0]`.
- Final displacement/stress changes 0.0174595% / 0.0624111%; criteria met.

Unzip into a new scratch directory and replay with
`python -m anvil inspect-forced-mode-study <directory>`. Tests mutate copies to
exercise incomplete evidence, native fields/times, checksums, input binding,
stale exports and child substitution. They never modify this fixture.

This small archive is distinct from the full 0.25 m, 6/12/20-mode fresh native
acceptance benchmark. It does not establish live Windows rendering or solver
acceptance. The ZIP is stored directly in Git, outside Git LFS, with byte
conversion disabled by `.gitattributes`.
