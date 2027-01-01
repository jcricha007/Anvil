# Installed flight comparisons and wall feedback

Start with the [pressure audit](INSTALLED_PRESSURE.md) and keep a separate mechanical control. Use a physically restrained linear assembly with reviewed pressure, opposing pressure, frame and contact model. Save each independent solve. The original producer job can be offline. The matching WHISPER reader is required to check the retained evidence again.

## Compare solved cases

Choose one question per [comparison](../src/anvil/fitted_flights.py). Use 2 to 32 reviewed cases with distinct labels and preview fingerprints. Every case must use the same installed kit, material cards, element order, solver family, targets, mechanical loads and supports.

| Mode | Keep fixed | Change |
| --- | --- | --- |
| structure | Same declared condition and identical pressure packets | Structural mesh size or local resolution |
| fluid | Same declared condition and structural mesh | Sampled fluid wall mesh |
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

## Screen deformation feedback

From a solved assembly with one retained wall, open **Studies → Wall feedback sensitivity**. Supply a positive reference length in mm and a trial pressure slope in Pa/m. Start with zero slope to reproduce the original response. A positive slope adds gauge pressure where the wall moves outward. Compare justified positive and negative bounds, keeping displacement within 0.1% of the reference length. Use relaxation above zero and at most one, with 2 to 50 trials. A failed convergence, pressure or motion check stops the study.

The [participant interface](../src/anvil/fitted_feedback.py) uses the original quadrature coordinates, normals, and area weights. Loads are minus gauge pressure times area along the normal. The return map uses the same interpolation, including offsets, as the transpose load map. Each trial checks force, moment, work and structural residual. The first trial must reproduce the retained field and motion. Inspect the one-way and final peaks, maximum pointwise change and iteration history. The built-in model uses an assumed slope and records **live_cfd = false**.

To test another participant, supply the window function with a reviewed view, [coupling settings](general-fsi.md), length in metres, evaluate and restore callbacks. Evaluate receives reference positions in metres, unit normals, current motion in metres, original gauge Pa and trial index. Return one finite gauge pressure per site. The participant must restore the same checkpoint before each evaluation and on exit. Commit no external solver state from this diagnostic. Geometry and normals remain fixed. This test excludes wall shear, fluid heating, transient flow, instability prediction and flutter.

## Verification

The [retained case tests](../tests/test_fitted_flights.py) exercise envelope selection, mesh isolation, mixed inputs and stale previews. The [feedback tests](../tests/test_fitted_feedback.py) compare a linear pressure law against a separately assembled tangent on both element orders. They cover cancellation, rollback, invalid loads and failed convergence. Use the [maintenance command](../scripts/Test-InstalledStudies.py) with the WHISPER switch to repeat them. All fields in these checks are manufactured. A reviewed matching aircraft, independent OpenFOAM and SU2 evidence and a [live coupling run](WHISPER_TWO_WAY_COUPLING.md) remain outstanding.
