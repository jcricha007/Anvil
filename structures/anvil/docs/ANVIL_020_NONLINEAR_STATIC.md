# ANVIL 020: nonlinear static foundation

Version 0.20.0 adds native CalculiX 2.23 large-deformation static analysis through the CLI and public Python API. ANVIL renders input, runs the existing bounded native process, checks each accepted load increment, and saves a portable archive. It does not implement a nonlinear equation solver. Whisper integration remains deferred.

## Qualified scope

- One connected isotropic C3D10 solid, with all six rigid motions restrained and zero prescribed support motion.
- Finite-deformation elastic response, optionally with rate-independent isotropic von Mises plastic hardening.
- One monotonically increasing, proportional dead-force pattern. Surface total forces become consistent reference nodal forces and keep their global directions. Pressure and follower loads are rejected.
- Automatic load increments on normalized pseudo-time 0 to 1. Explicit initial/minimum/maximum sizes and maximum increment count (1–200); per-process timeout up to 3600 seconds and existing output-size/cancellation limits.
- Every accepted increment includes SI displacement, reactions, four unaveraged Cauchy stress tensors and equivalent plastic strains per element. Elastic cases report zero plastic strain.
- Native STA attempts/iterations and CVG residual/correction history, including raw logs on failure. Failed or partial runs cannot open as checked results.
- Checksummed immutable archive replay, copy, full-history CSV and selected-increment VTU export. Graphics remain optional.

The Qt desktop retains its existing static/modal/buckling controls. Nonlinear request editing, plotting and increment review in that desktop are subsequent work. This foundation does not qualify contact, prescribed nonzero displacement, unloading/cyclic paths, follower pressure, arc-length/snap-through, damage, fracture, creep or general material models. Convergence does not establish stability or a failure load.

## Material and numerical conventions

`SolidNonlinearRequest` wraps an existing `SolidCase`; `kinematics` is explicitly `large_deformation`. The optional `plastic_curve` is an array of `PlasticPoint` records: true yield stress in Pa and dimensionless equivalent plastic strain. The first plastic strain must be zero, subsequent strains strictly increase, and stresses cannot decrease. Supply at least two points. Empty means elastic. Engineering total stress/strain must be converted before entry. ANVIL rejects a result whose plastic strain exceeds the supplied curve rather than silently accepting CalculiX's end-of-curve extension.

The load factor is pseudo-time, not elapsed physical time. Default increment sizes are initial 0.1, minimum 1e-6 and maximum 0.1, with at most 100 increments. CalculiX owns Newton iteration and cutbacks; its default convergence controls remain active.

The finite elastic benchmark uses CalculiX's St Venant–Kirchhoff behavior: second Piola stress is linear in Green–Lagrange strain. Large elastic stretches are numerical checks of that law, not evidence that a real material remains elastic at those strains. The plastic model follows CalculiX's finite-strain isotropic formulation. See the upstream [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf), *STEP, *STATIC, *PLASTIC, *NODE PRINT and *EL PRINT.

## Independent checks and replay

Every DAT frame must bind to exactly one accepted STA increment, with matching time, sequential increment IDs, a matching final CVG iteration and final factor 1.0. DAT tables must contain every expected node and Gauss point with finite values. Partial and duplicate tables are rejected.

At each integration point ANVIL computes the deformation gradient F from the reference mesh and displacement. Positive det(F) is required. It converts native Cauchy stress to first Piola stress, P = det(F) sigma F^(-T), and integrates reference gradients to recover internal nodal forces. These are integration and verification operations, not a second solver.

Each frame must pass force balance, moment balance about the **deformed** coordinates, zero support motion, native free-force residual, independently integrated free-force residual and stress-derived reactions. Relative tolerance is 0.005, using summed load/reaction magnitudes for force scaling and reference model span for moment scaling. Equivalent plastic strain must remain nonnegative and nondecreasing. Linear energy-work identities are not applied to this nonlinear path.

The status `equilibrium_checks_passed` describes these checks. It does not certify general constitutive accuracy, tangent stability, mesh convergence or an engineering design. Reopen verifies file hashes, budgets, request/deck binding, native version/completion, and reconstructs all frames/checks from native DAT/STA/CVG. Stored result JSON cannot replace native evidence.

VTU stores displacement/reaction at nodes and the four unaveraged Gauss values as cell components. Stress components use xx, yy, zz, xy, yz, zx; the 24-component tensor field groups six components per Gauss point. No averaged nodal stress is invented. Exported points remain reference coordinates; displacement is a separate field for warping.

## Native qualification

`acceptance-nonlinear` builds a 0.06 × 0.03 × 0.02 m tension block on three Gmsh meshes (0.025, 0.018 and 0.012 m target size), then repeats the finest mesh with half-sized increments. All cases use E = 70 GPa and nu = 0.3.

For elastic free lateral contraction, the closed-form nominal axial stress is P11 = E/2 (lambda^3 - lambda). With lambda = 1.1 the reference is 8.085 GPa nominal stress and 0.006 m extension. The native solution matches 10% extension within output precision. A linear calculation at the same force would predict 11.55% extension.

For plasticity, yield stress is 70 MPa, hardening slope 7 GPa, and final nominal stress 84 MPa. The approximate small-strain limit epsilon = sigma/E + (sigma - sigma_y)/H predicts 0.0032 strain. Native finite-strain results are approximately 0.00323847 with maximum equivalent plastic strain 0.00203307: 1.202% from this approximate limit, within the explicit 1.5% benchmark bound. This comparison is not an exact finite-strain plastic solution. Halving increments changes axial strain by 0.0168% (bound 0.1%). The homogeneous solution is unchanged across the three meshes within output precision; this patch test does not qualify stress concentrations or general bending accuracy.

Additional tests cover real two-increment native fixtures, checksums and resealed-result tampering, truncated tables, partial load paths, hardening-curve coverage, CSV/VTU field mapping, bounded increment failure, pre-cancellation, short Windows workspaces and finite-deformation bending equilibrium. Fixtures use LF bytes on every platform.

## Windows use and acceptance

From `structures/anvil`, with the existing environment and CalculiX executable configured:

```powershell
& .\.venv\Scripts\python.exe -m pip install -e ".[test,solids,viewer]"
$env:ANVIL_GMSH_TEST = "1"
& .\.venv\Scripts\python.exe -m pytest tests/test_nonlinear.py tests/test_nonlinear_native.py -ra
& .\.venv\Scripts\python.exe -m anvil acceptance-nonlinear --require-native --output runs
```

The native tests require `ANVIL_CALCULIX_EXECUTABLE` to point to CalculiX 2.23. Without it the native module skips; that is not native acceptance. These tests do not need a Qt display.

To prepare and solve a new nonlinear case (use new output paths if these already exist):

```powershell
$mesh = & .\.venv\Scripts\python.exe -m anvil mesh-solid examples/nonlinear-block-geometry.json --output runs | ConvertFrom-Json
& .\.venv\Scripts\python.exe -m anvil solid-demo $mesh.mesh --mode tension --force 50400 --output runs/nonlinear-case.json
& .\.venv\Scripts\python.exe -m anvil nonlinear-request runs/nonlinear-case.json --plastic-curve examples/isotropic-plastic-curve.json --output runs/nonlinear-request.json
$run = & .\.venv\Scripts\python.exe -m anvil solve-nonlinear runs/nonlinear-request.json --output runs | ConvertFrom-Json
& .\.venv\Scripts\python.exe -m anvil inspect-nonlinear-run $run.directory
& .\.venv\Scripts\python.exe -m anvil export-nonlinear-csv $run.directory --output exports
& .\.venv\Scripts\python.exe -m anvil export-nonlinear-vtu $run.directory --increment 1 --output exports/nonlinear-first.vtu
```

`solid-demo` uses its existing material defaults; set the case's modulus to 70 GPa to reproduce the benchmark above. `acceptance-nonlinear` sets it explicitly. `export-nonlinear-input` creates an input-only archive and never reports native success. `copy-nonlinear-run` revalidates a portable copy. `anvil schema solid-nonlinear` prints the request schema.

Python entry points: `SolidNonlinearRequest`, `PlasticPoint`, `solve_nonlinear`, `export_nonlinear_input`, `read_nonlinear_run`, `copy_nonlinear_run`, `export_nonlinear_csv`, `export_nonlinear_vtu`. The solve service accepts `cancel_event` and `executable` keyword arguments. A `NativeCheckError` includes the diagnostics directory; inspect its `run.json` and native logs on failure.
