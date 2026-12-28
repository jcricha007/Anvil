# ANVIL 027 native composite reference

`composite/` is the unmodified output of the 027 sequential native acceptance
case `composite_axial_fixed`, generated 2026-10-31 UTC (2026-10-30 America/New_York).
It contains 194 C3D10 elements, 439 nodes, two perfect-bonded bodies and the
complete checked Elmer source in `thermal-source.zip`. No native solver output
was synthesized or rounded after execution. Generated request/result/report
records retain the original checksums and executable hashes.

The first body is 0.04 m long with E=70 GPa; the second is 0.06 m with E=210 GPa.
Both have a 0.02×0.02 m cross-section, nu=0, alpha=1e-5/K, initial reference 300 K
and transferred native temperature 350 K. Both ends restrain axial motion while
minimal transverse supports permit uniform lateral thermal expansion.

Expected axial stress is -58.333333 MPa, interface force -23333.333333 N into
the left body and the opposite into the right; interface axial displacement
is -13.333333 micrometres. Elastic energy is 0.583333333 J, thermal-strain work
-1.166666667 J, and applied force work is zero.

CalculiX: official `https://www.dhondt.de/ccx_2.23.tar.bz2` Linux executable,
SHA-256 `31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
Its required libgfortran4 was extracted locally from Ubuntu's official
`libgfortran4_7.5.0-3ubuntu1~18.04_amd64.deb`; no system runtime was replaced.

Elmer 26.2: official ElmerCSC/elmerfem source
`ab1ecf1b846f5f4e577434e6195153e3581304ed`, codeload archive SHA-256
`35bdbbbbe1bca54177859594efd06e86c2bce1f043a1ea0ac9d4e6f2262dcc33`.
Built with GCC/gfortran 13.3, CMake 4.4.4, system BLAS/LAPACK and bundled
UMFPACK; MPI, GUI and Post disabled. Executable SHA-256
`efc30b371c1b1bc010e177d577ecc1eb9fd12f1efe8669c512e61bb013d3f5c0`.
The tarball banner reports Version 26.2-unknown / Rev unknown; the source
archive hash and pinned commit provide build provenance separately.

Python 3.12.14, NumPy 2.5.4, SciPy 1.18.1, PyCCX 0.2.0, Gmsh 4.15.2.
Reopening does not execute either native binary. Source temperature and exact
mesh/body bindings are reverified; physical fields/checks are independently
recomputed. Archive integrity is not a cryptographic authorship claim.
