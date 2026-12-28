# Native prestressed elastic fixture

`elastic.zip` retains exact native bytes for Windows/Linux replay. Generated on
2026-11-01 with the official Linux CalculiX 2.23 binary, SHA-256
`31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
Gmsh 4.15.2 generated 83 straight-sided C3D10 elements / 194 nodes in a
0.08 × 0.02 × 0.02 m box. The xmin face is clamped. The xmax face carries
the dead resultant (150, 2, -5) N. Density is 2700 kg/m³; the exact material
and two-increment elastic preload controls are retained in `request.json`.

The fixture includes a separately checked nonlinear source, a repeated static
plus perturbative modal run, and a repeated static plus tangent/mass export.
First four frequencies are 2508.919, 2513.05, 9442.599 and 12835.29 Hz.
Minimum scaled tangent Cholesky pivot is 0.00376850; independent tangent modal
energy error is 5.402e-11. Native solver bytes are not synthesized by tests.

ZIP SHA-256: `7884e557c83edc6ae3fb5520d315d62f6da221e1e85e853757139d0703ef4ef5`.
The archive is 497,042 bytes. Tests extract this repository-owned ZIP into a
temporary directory and replay all bound inputs/results before using them.
