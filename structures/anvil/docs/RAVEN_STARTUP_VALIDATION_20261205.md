# Vulcan startup and Raven meshing follow-up

ANVIL now opens a new 3D workbench on the bundled Vulcan Rev 001 CAD preset with a lightweight geometry preview. It does not launch a mesher or solver at startup. Project restore and incoming HELIX geometry replace the preset. The wheel includes the compressed STEP and its matching preview, independently of WHISPER or Git LFS hydration.

The reported failure was reproduced from Raven T02 (SHA-256 `309dd9457e94e6be10b4e2c4f1552aedecb0055834f91164d9254c5a6cfdbaeb`). Uniform 25 mm surface sizing caused Gmsh's segment/facet intersection error. Surface curvature refinement got past that error, but projecting quadratic midside nodes onto the thin CAD surfaces produced inverted elements. High-order optimization did not resolve that trial.

The new **Thin features** CAD mesh profile uses 12 curvature samples per circle, a minimum spacing of one tenth the selected bulk spacing, and straight-sided C3D10 elements. This is an explicit geometry approximation; the source CAD is unchanged. The original curved profile remains available. All node/element limits, element Jacobian validation and the 2% CAD/mesh volume check remain enforced.

An independent issue was found in the quick CAD volume estimate: Raven T02's default volume was about 0.09034 m³, whereas adaptive integration converged to 0.09717332224 m³. The new profile integrates the selected SI BREP at relative tolerances 1e-7 and 1e-9, checks convergence and records both that evidence and Gmsh's original estimate. This does not use the mesh to define its own reference volume.

Native runs at 25 mm bulk spacing:

| Source | Nodes | C3D10 elements | CAD volume m³ | Mesh volume m³ | Relative difference |
|---|---:|---:|---:|---:|---:|
| Raven T01 | 119,524 | 65,314 | 0.09626958169 | 0.09618960636 | 0.0831% |
| Raven T02 | 126,249 | 68,748 | 0.09717332224 | 0.09709170848 | 0.0840% |

T01 SHA-256: `dc8f648918c063102bacea8d76e2c541697cb9d57b810dbf9434ed48d7196988`.

Both runs passed mesh-model admission, Jacobian checks and volume agreement. No structural solve, stress convergence or flight qualification was performed. The pinned Vulcan preset is a display/CAD starting point, not a qualified structural mesh: the current Vulcan CAD failed the tighter validity check in a separate meshing trial.

Validation: 42 focused preset, save/restore, solid model, process cancellation and archive tests; 10 CAD-volume/native-meshing/preset tests (two preset tests overlap); wheel build and bundled CAD checksum inspection. Test scratch paths were shortened after Windows path limits affected an initial test run. Local adaptive-volume runs use the existing OCP 7.9.3.1.1 installation; the package declares the VTK-independent OCP build to avoid conflicting with ANVIL's viewer VTK version. Fresh dependency installation could not be verified from this environment's package index.

Retained local evidence: `C:/workspace/anvil-raven-adaptive-validation/solid-mesh-20261205T201329.192870Z-fd8d59ce` and `C:/workspace/anvil-raven-adaptive-validation/solid-mesh-20261205T201341.744644Z-1f2ffcc6`.

## HELIX reference autofill

New HELIX CFD exports include generated wing reference area, mean aerodynamic chord and the declared moment origin in the existing STEP validation sidecar. Linking that STEP in WHISPER fills all five force/moment reference fields only after checking the STEP SHA-256 and reference values. Body-frame origins are converted to the STEP's geometry axes (X aft, Y right, Z up); an origin at zero remains zero and is not silently replaced with a guessed CG. The fields remain editable. Old exports without reference metadata require a fresh export; mismatched metadata leaves current fields unchanged and reports why.

Validation: 22 WHISPER linking/reference checks and five HELIX CFD-export checks passed, including nonzero origin conversion, stale metadata refusal and actual CAD export/readback.
