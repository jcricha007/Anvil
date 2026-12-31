# Exchange installed wall motion with WHISPER

Start with the [one-way checks](INSTALLED_PRESSURE.md), independent mesh and domain studies and the [paired solver comparison](FLIGHT_COMPARISON.md). Keep a mechanical control. The commands below use a solved, physically restrained linear assembly with one retained marker, standard WHISPER convergence criteria and the matching WHISPER reader. The desktop slope study remains a separate sensitivity check.

This is one quasi-static, pressure-only equilibrium calculation. Area, normals and the structural map stay on the reference surface. It excludes wall shear, moving contact, transient flow, heat transfer, flutter and large rotations. Every result has **flight_qualified = false**.

## Choose the reference

In an empty working directory, put the reviewed assembly in a folder named installed. Check the preview and choose a physical reference length for the displacement cap. The example uses 1000 mm. Use the marker from that preview and retain the chosen settings throughout the exchange.

~~~powershell
$preview = Get-Content .\installed\preview.json -Raw | ConvertFrom-Json
$plan = [ordered]@{
    directory = 'installed'
    preview_sha256 = $preview.sha256
    length_mm = 1000
    settings = @{
        region = $preview.data.setup.flight.markers[0]
        relaxation = 0.5
        max_iterations = 30
        max_displacement_fraction = 0.001
    }
    replies = @()
}
[IO.File]::WriteAllText((Join-Path $PWD 'start.json'), ($plan | ConvertTo-Json -Depth 5))
~~~

Use a new output path outside all retained inputs for each command. Relative case paths resolve from the plan directory. The first evaluation must recover the reviewed pressure and structural motion. A missing result or a different preview stops the exchange.

## Exchange files with a separate solver

~~~powershell
python -m anvil.fitted_exchange start.json request-02.json
~~~

When status is **awaiting_pressure**, the request contains the marker, global point IDs in packet order, absolute positions_m and displacement_m relative to the original wall. Use metres in ANVIL body coordinates (+X aft, +Y right, +Z up). For Slipstream, IDs index the exported wall. Transform back through the recorded frame before moving the native mesh. Always start from the same reference geometry. Keep the original connectivity, face order, solver settings, opposing pressure and coordinate frame. Run the solver again and export a new checked WHISPER pressure bundle for this marker. The example calls it pressure-02. A packet JSON alone is insufficient.

~~~powershell
python -m anvil.fitted_exchange start.json after-02.json --append request-02.json pressure-02
python -m anvil.fitted_exchange after-02.json result-02.json
~~~

The append command regenerates the pending request, checks its fingerprint and the actual returned wall, binds the packet and validates the new plan. It writes absolute paths and leaves the original plan intact. If result-02.json requests more pressure, use it as the next request with after-02.json as the plan. Continue until data.status is **equilibrium_checks_passed**. A failed residual or geometry check, a reused execution record and an exhausted iteration limit cannot produce an accepted result. Relocate case and reply directories in a copy of the plan when moving machines. Keep all reviewed fingerprints unchanged.

This route supports retained SU2 or Slipstream evidence. Slipstream needs an external participant that can move and preserve the exported wall. ANVIL checks the returned Slipstream surface and histories. Verify volume quality and fixed outer boundaries in OpenFOAM separately.

## Run an owned SU2 participant on Windows

Select the reviewed SU2 8.5.0 executables and matching WHISPER process owner. The reference requires an all-tetrahedral fluid mesh. Supply the original preparation recipe for a canonical source. Omit the recipe for a preserved Windows capsule.

~~~powershell
python -m anvil.fitted_native_exchange start.json .\owned --su2-def $env:SU2_DEF --su2-cfd $env:SU2_CFD --recipe .\recipe.json
python -m anvil.fitted_exchange .\owned\replay.json .\rechecked.json
~~~

Both environment variables must contain absolute executable paths. Each trial starts from the original volume mesh and preserves the fixed boundaries. ANVIL checks tetrahedral orientation, volume ratio, actual wall motion, binary fingerprints and the exact mesh used by the fluid solver. It records trial files in a new folder and publishes equilibrium.json only after replay. An interrupted folder is diagnostic evidence. Start a new run in a fresh directory.

## Interpret the result

The [wall operator](../src/anvil/fitted_exchange.py) projects motion from structural integration sites to fluid vertices, then corrects the normal work error for each nodal pressure basis function. Inspect max_projection_difference_m and normal_work_defect_m for every exchange. Review the largest projection difference against the motion scale. Large differences can indicate inadequate resolution even when work balances.

Check both force and displacement residuals in the history. Compare member peaks, reaction and load balance, wall work and the maximum change from the original one-way motion. Repeat with tighter tolerances, different relaxation and refined meshes before interpreting a response.

[File exchange tests](../tests/test_fitted_exchange.py) use manufactured OpenFOAM and SU2 records on both element orders. [Windows dispatch tests](../tests/test_fitted_native_exchange.py) substitute the deformation and CFD calls. They cover rollback, mesh errors and replay without executing SU2. A representative aircraft run with live participants remains open.
