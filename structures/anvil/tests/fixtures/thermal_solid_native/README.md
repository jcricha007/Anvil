# Elmer 26.2 steady composite-wall evidence

`composite` is an unchanged native solve and derived checked archive produced
with ANVIL 0.26.0 on Linux/Python 3.12.14, using Gmsh 4.15.2 and Elmer 26.2.
The two straight quadratic tetrahedral bodies have lengths 0.04 / 0.06 m,
conductivities 10 / 40 W/(m K), cross section 0.02 × 0.02 m, and end temperatures
400 / 300 K. The 194-element mesh transfers 80/11 W across its perfect interface.

Source: official ElmerCSC/elmerfem commit
`ab1ecf1b846f5f4e577434e6195153e3581304ed`.
Source archive SHA-256:
`35bdbbbbe1bca54177859594efd06e86c2bce1f043a1ea0ac9d4e6f2262dcc33`.
Linux ElmerSolver SHA-256:
`9f6627fd89bc66d2b6e1008ba4adbe8c09597d2e7b82139ecb498e74ae65ee13`.
Built with GCC/gfortran 13.3, CMake 4.4.4, system BLAS/LAPACK, bundled UMFPACK,
MPI/GUI/Post/Ice disabled. The tarball build reports revision `unknown`; the
source identity above is separately recorded build provenance, not inferred
from the solver's version banner. Runtime itself is not committed.

Generated through `acceptance-thermal-solids --require-native`; the request,
SIF, Elmer mesh files, version/solve logs and native raw Float64 VTU are retained
byte-for-byte. The VTU is binary: `.gitattributes` disables newline conversion.
Text evidence uses LF. `run.json` hashes every artifact and the checked reader
replays temperature, complete high-order topology and physical heat checks.

Fixture replay tests the reader and verification pipeline. It does not qualify
an installed Windows executable or establish arbitrary-geometry mesh accuracy.
Run the fresh native acceptance command for that runtime.
