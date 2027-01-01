# Installed flight comparisons and wall feedback

Start with the [pressure audit](INSTALLED_PRESSURE.md) and keep a separate mechanical control. Use a physically restrained linear assembly with reviewed pressure, opposing pressure, frame and contact model. Save each independent solve. The original producer job can be offline. The matching WHISPER reader is required to check the retained evidence again.

## Compare solved cases

Choose one question per [comparison](../src/anvil/fitted_flights.py). Use 2 to 32 reviewed cases with distinct labels and preview fingerprints. Every case must use the same installed kit, material cards, element order, solver family, targets, mechanical loads and supports.

| Mode | Keep fixed | Change |
| --- | --- | --- |
| structure | Same declared condition and identical pressure packets | Structural mesh size or local resolution |
| fluid | Same declared condition and structural mesh | Sampled wall or controlled volume mesh |
| domain | Same wall mesh, mesh policy, operating point and structure | Outer bounds and corresponding volume mesh |
| envelope | Same structural and sampled wall meshes | Declared condition and pressure packet |

Check the producer's actual operating condition and domain separately. Condition names are reviewer declarations. A wall mesh fingerprint describes the saved points and triangles, including their ordering. It cannot verify far-field extent, volume resolution or flight conditions. Keep domain studies and solver families separate. Check both mesh studies before interpreting an envelope.

For example, put two completed case directories named coarse and fine side by side. After reviewing their previews, create and retain the following plan once. The pin is the sha256 field inside each preview. Never refresh it automatically to bypass a changed-input warning.

~~~powershell
$cases = foreach ($name in 'coarse', 'fine') {
    $preview = Get-Content (Join-Path $name 'preview.json') -Raw | ConvertFrom-Json
    [ordered]@{
        label = $name
        directory = $name
        condition = 'reference condition'
        preview_sha256 = $preview.sha256
    }
}
$plan = [ordered]@{ mode = 'structure'; cases = $cases }
[IO.File]::WriteAllText((Join-Path $PWD 'resolution.json'), ($plan | ConvertTo-Json -Depth 5))
python -m anvil.fitted_flights resolution.json comparison.json
~~~

Paths in the plan are relative to the plan file. Use a new output outside every case. Inspect the pressure-only, mechanical and combined contributions, signs, coverage, resultant forces and moments. Check member motion, peak von Mises stress, cell index and centroid. The governing case can differ by member and quantity. A centroid locates a cell, not the exact stress peak. Compare fixed sites separately with the [joint study](FACE_TRANSFER.md). The output always records **flight_qualified = false**. It does not establish a flight limit.

## Compare OpenFOAM with SU2

Use the [paired reader](../src/anvil/fitted_pair.py) after checking each solver's spatial and domain studies separately. The inputs are two solved installed directories. Use the same structural mesh, physical assembly, target parts, pressure reference, constraints, event loads, projection settings and moment origin. Each solution must have one closed wall with consistent winding. The two fluid meshes and marker names may differ.

The command below shows plan construction. These numerical limits are illustrative for the 10 mm manufactured check. Replace the declarations and limits with values justified for the intended comparison before reviewing results.

~~~powershell
function Get-InstalledCase($folder) {
    $view = Get-Content (Join-Path $folder 'preview.json') -Raw | ConvertFrom-Json
    [ordered]@{
        directory = $folder
        preview_sha256 = $view.sha256
        condition = 'matched reference'
        label = $folder
    }
}
$pair = [ordered]@{
    openfoam = Get-InstalledCase 'foam'
    su2 = Get-InstalledCase 'su'
    limits = [ordered]@{
        velocity_m_s = 0.001
        density_kg_m3 = 0.0001
        extent_mm = 0.001
        area_relative = 0.001
        volume_relative = 0.001
        force_n = 1e-8
        moment_nm = 1e-10
        nodal_load_l2_n = 1e-8
        motion_mm = 1e-9
        stress_pa = 0.001
    }
}
[IO.File]::WriteAllText((Join-Path $PWD 'pair.json'), ($pair | ConvertTo-Json -Depth 5))
python -m anvil.fitted_pair pair.json paired-result.json
~~~

The check reads incompressible Slipstream speed, density and the rotated native +X direction. For SI ideal-gas SU2 Euler with zero sideslip it derives velocity from Mach, gas properties, temperature and angle of attack. Both require atmospheric pressure as the opposing pressure. The maximum coordinate difference over bounding boxes and area centroids, total area and enclosed volume screen for geometry mismatches. Confirm the actual exterior revision separately.

Incompatible inputs stop before publication. Response differences beyond the supplied bounds write the comparison and return a nonzero exit code. Force and moment differences are OpenFOAM minus SU2, pressure only. Inspect all components, the load-vector norm and the largest pointwise displacement and cell stress differences. These measures can reveal a different distribution even when net resultants agree. Viscous and compressibility assumptions can differ. Passing the comparison does not establish aerodynamic accuracy.

The [closed-wall regression](../tests/test_fitted_pair.py) exercises a linear pressure gradient on a structural tetrahedron. One route samples a Slipstream wall. The other surrounds the same body with twelve synthetic SU2 fluid cells. Each gives +0.0001 N in X. Doubling one pressure gradient exceeds the comparison limits and a 10% speed mismatch stops the comparison.

## Screen deformation feedback

For actual solver responses use the [installed wall exchange](WALL_EXCHANGE.md). It accepts checked response bundles or runs a Windows SU2 participant. Use the sensitivity study below to assess which cases warrant that work.

From a solved assembly with one retained wall, open **Studies → Wall feedback sensitivity**. Supply a positive reference length in mm and a trial pressure slope in Pa/m. Start with zero slope to reproduce the original response. A positive slope adds gauge pressure where the wall moves outward. Compare justified positive and negative bounds, keeping displacement within 0.1% of the reference length. Use relaxation above zero and at most one, with 2 to 50 trials. A failed convergence, pressure or motion check stops the study.

The [participant interface](../src/anvil/fitted_feedback.py) uses the original quadrature coordinates, normals, and area weights. Loads are minus gauge pressure times area along the normal. The return map uses the same interpolation, including offsets, as the transpose load map. Each trial checks force, moment, work and structural residual. The first trial must reproduce the retained field and motion. Inspect the one-way and final peaks, maximum pointwise change and iteration history. The built-in model uses an assumed slope and records **live_cfd = false**.

To test another participant, supply the window function with a reviewed view, [coupling settings](general-fsi.md), length in metres, evaluate and restore callbacks. Evaluate receives reference positions in metres, unit normals, current motion in metres, original gauge Pa and trial index. Return one finite gauge pressure per site. The participant must restore the same checkpoint before each evaluation and on exit. Commit no external solver state from this diagnostic. Geometry and normals remain fixed. This test excludes wall shear, fluid heating, transient flow, instability prediction and flutter.

## Verification

The [retained case tests](../tests/test_fitted_flights.py) exercise envelope selection, mesh isolation, mixed inputs and stale previews. The [feedback tests](../tests/test_fitted_feedback.py) compare a linear pressure law against a separately assembled tangent on both element orders. They cover cancellation, rollback, invalid loads and failed convergence. Use the [maintenance command](../scripts/Test-InstalledStudies.py) with the WHISPER switch to repeat them. All fields in these checks are manufactured. A reviewed matching aircraft, independent OpenFOAM and SU2 evidence and a [live coupling run](WHISPER_TWO_WAY_COUPLING.md) remain outstanding.

## Controlled comparison and wall replay

The installed studies menu accepts an existing comparison or wall-exchange
plan that includes this exact preview and directory. It reruns the retained
calculation in the worker. Export the evidence from the same review. Use the
native CLI for new solver launches. The slope study accepts an optional peak
wall displacement limit in mm and flags whether feedback changes the decision.

Add controls to every case for a controlled comparison. Include aircraft_sha256,
mechanical_control_sha256, solver_version, velocity_m_s (installed XYZ),
ambient_pa, temperature_k, density_kg_m3, boundary_conditions_sha256,
volume_mesh_sha256, mesh_policy_sha256 and domain_min_m and domain_max_m
(installed XYZ). Use lowercase SHA-256 over each reviewed source artifact.
The stored pressure source independently supplies velocity, density and
pressure for matching incompressible Slipstream or ideal-gas SU2 Euler cases.
SU2 temperature is also checked. Other controls are reviewer declarations.
Record revisions and retain the original artifacts for independent review.

Choose domain to vary the outer limits and volume mesh, with identical
sampled walls, mesh policy, operating point, mechanical control and structure.
Choose fluid for volume refinement with fixed outer limits. Structure fixes
the entire pressure packet. Envelope changes only the declared flow conditions
at fixed mesh. Legacy plans remain explicitly labelled as declarations.
An agreement screen cannot establish independence or flight qualification.
