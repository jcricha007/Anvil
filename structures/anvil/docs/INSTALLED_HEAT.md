# Installed heating and thermal expansion

Open a solved restrained assembly and select **Studies → Conduction and thermal expansion**. Save the review with its baseline. WHISPER and external thermal executables are optional for this workflow. Use the separate thermal solid workflow for face boundary conditions and external solver comparisons.

## Inputs

- The reference temperature is stress-free and initializes every free temperature. Use kelvin. At least one whole member must be held at a specified temperature from time zero.
- Enter total power in watts for each heated member. A positive value adds heat uniformly by volume. Negative values remove heat. Unlisted members have no source. The remaining exposed surfaces are insulated.
- Set one positive **total** conductance in W/K per connection. The mechanical interpolation sites and their relative weights distribute heat. Supply the conductance independently. Never convert a spring stiffness to a conductance.
- Match each member's installed material by name. Supply the property source and revision, conductivity in W/(m K), specific heat in J/(kg K) and linear expansion per K. Density, modulus, Poisson ratio and fixture come from the baseline. Review the thermal inputs after any material change.
- Set steps to 0 for steady state or 1–240 for backward Euler. Enter a positive time step in seconds even for steady state, where the field is ignored.

## Interpretation

The [solver](../src/anvil/fitted_heat.py) uses consistent capacity and source integration for linear and straight quadratic tetrahedra. At each step it checks the free residual and input minus storage minus heat rejected at prescribed temperatures. Positive joint power flows from the reported member A toward B. The weighted jump is the contact average, which can differ from the maximum nodal temperature difference.

Thermal strains use the current temperature relative to the stress-free reference. The calculation solves only the incremental displacement caused by expansion with the original mechanical supports and linear joints. Review principal stresses as well as von Mises, especially under multiaxial restraint. The history records the largest sampled integration-point von Mises stress at each step. The viewport shows final member summaries. Do not add scalar peaks to a mechanical stress result.

The basic conduction study assumes isotropic constant properties and small displacements. Select the separate surface heat transfer study below for convection, radiation or thermal property tables. Both omit thermal mass from lumped equipment, contact opening, flow heating and temperature-dependent strength. Use a restrained assembly with fixed connection sites. Floating pins and moving attachments require separate modeling. Review interpolation overshoot and refine the mesh and time step before interpreting local values.

## Convection, radiation and thermal tables

Select **Convection, radiation and thermal tables** for a nonlinear steady solution or backward Euler steps. Sinks are optional here. Each exposed plane specifies the member, signed outward normal, installed coordinate on that axis in mm, ambient temperature, convection coefficient and emissivity. For example, apply the following to the synthetic wing.

~~~json
[{"member":"Skin","normal":"+Z","position_mm":4,"ambient_k":293.15,"film_w_m2k":50,"emissivity":0.85}]
~~~

The selection covers the whole matching planar face set. The solver clips coincident opposite faces of other members before integration and rejects a fully concealed face. Verify the reported area. Gaps, internal cavities and fluid access still require review. The model assumes large isothermal surroundings with a view factor of one. A zero coefficient turns off convection and zero emissivity turns off radiation. A face cannot be selected twice or overlap a fixed-temperature member. Positive watts leave the solid.

Optional tables override the sourced constants by member. Each row gives temperature in K, conductivity in W/(m K), specific heat in J/(kg K) and instantaneous linear expansion per K. Retain the matching material and source in the properties entry.

~~~json
{"Skin":[[280,150,900,0.000023],[330,130,950,0.000025]]}
~~~

The [solver](../src/anvil/fitted_environment.py) samples conductivity at the element mean, integrates specific heat over each temperature increment, and integrates expansion from the stress-free reference at nodes. Mechanical moduli remain constant. Refine steep gradients and verify the temperature range. Iteration failure, ambiguous faces and extrapolation block the result. The reported heat balance includes storage, prescribed sinks, radiation and convection.

For the coarse [finite face](FACE_TRANSFER.md) shear case at 16 divisions, apply the above examples and the same sink, source and contacts used below. At steady state the C3D10 model reached 300.016 K and rejected 0.982928 W through Root, 0.015537 W by convection and 0.001535 W by radiation. Five steps of 0.1 s gave 295.174 K at 0.5 s. These synthetic inputs test the workflow only.

## Independent temperature checks

### Two-material wall with retained Elmer results

Run the following from the repository root in the ANVIL environment. The [native Elmer 26.2 archive](../tests/fixtures/thermal_solid_native/README.md) contains the solver inputs, log and binary result. The comparison rechecks the archive, then assembles the steady ANVIL conduction matrix for each material on the same mesh. Shared interface nodes enforce a perfect bond. The calculation uses fixed end temperatures of 400 K and 300 K and insulated sides.

~~~powershell
python -m anvil.fitted_thermal_check --composite structures/anvil/tests/fixtures/thermal_solid_native/composite
~~~

The 40 mm and 60 mm layers conduct at 10 and 40 W/(m K) through a 20 mm square section. The resulting thermal resistance is 13.75 K/W. The two solvers and the analytical solution gave 7.272727 W flowing from left to right. The largest ANVIL to Elmer difference was 1.011 × 10⁻⁸ K over 439 nodes and 194 quadratic tetrahedra. The check requires agreement within 0.001 K at every node and 0.000001 W on both sides of the interface. This verifies steady conduction on this mesh only. It reuses a previous Linux run and cannot establish contact conductance, radiation or transient accuracy.

### Slab with two convective faces

The [film comparison](../src/anvil/fitted_thermal_check.py) uses a 10 mm cube with conductivity 20 W/(m K). The two X faces exchange with 300 and 330 K ambients at 2000 W/(m² K). Other faces are insulated. Compare every node with T = 310 + 1000 x for x in metres, requiring error below 0.001 K. Both ANVIL tetrahedral orders and a fresh CalculiX 2.23 brick run reproduced 310 and 320 K surface temperatures. Elmer 26.2 execution remains pending.

~~~powershell
python -m anvil.fitted_thermal_check
python -m anvil.fitted_thermal_check --ccx $env:ANVIL_CALCULIX_EXECUTABLE
python -m anvil.fitted_thermal_check --export-elmer --runs .\film-input
python -m anvil.fitted_thermal_check --elmer $env:ANVIL_ELMER_EXECUTABLE --runs .\film-comparison
python -m anvil.fitted_thermal_check --read-elmer $completedRun
~~~

The export command needs Gmsh 4.15.2. It generated a 423-node, 184-element input deck on Windows. The export is marked input-only and cannot pass as a solution. On a computer with ElmerSolver 26.2, run the solver command, then copy the complete run directory named in its result. Set $completedRun to that directory to check it again on another computer. The reader rechecks the native archive and requires the slab recipe and material, boundary and geometry identities. It rejects the composite archive for this comparison even though that archive passes its own solver checks.

### Run the exact prepared mesh

Use the directory and case_sha256 reported by the export on the first machine. Copy the complete input directory unchanged and keep the fingerprint separately. In the following commands, $inputFolder is that copy, $pin is the original fingerprint and $completedRun is the resulting thermal solid directory. Choose a new output folder outside the input.

~~~powershell
python -m anvil.fitted_thermal_check --prepared $inputFolder --case-sha256 $pin
python -m anvil.fitted_thermal_check --prepared $inputFolder --case-sha256 $pin --elmer $env:ANVIL_ELMER_EXECUTABLE --runs .\film-execution
python -m anvil.fitted_thermal_check --prepared $inputFolder --case-sha256 $pin --read-elmer $completedRun
~~~

The first command checks the complete mesh, materials, boundary conditions, file inventory and every regenerated native input byte. The second runs the checked case directly with ElmerSolver 26.2 without remeshing. The third requires the completed archive to have the same case fingerprint. Only the latter two can report Elmer field agreement. A fresh native solver comparison remains outstanding for the film slab.

### Separate time and space errors

Run the [independent slab checks](../src/anvil/fitted_thermal_reference.py) with the same conductance, ambients and geometry.

~~~powershell
python -m anvil.fitted_thermal_check --benchmarks
~~~

The transient starts uniformly at 300 K with density 1000 kg/m³ and specific heat 1000 J/(kg K). Subtract the linear steady solution. With half thickness as the length scale the dimensionless film coefficient is 0.5. Expand the remaining linear initial field in even cosines and odd sines satisfying the two film conditions. Compare exponential decay against backward Euler decay of those same continuous-space modes to isolate time discretization. Compare the numerical field to the latter series to isolate mesh error.

At one second the temporal maximum on the two-division grid fell from 0.35685 K at 4 steps to 0.04464 K at 32 steps. At 32 fixed steps the maximum spatial differences were as follows.

| Order | Divisions per edge | Maximum spatial error in K |
| --- | --- | --- |
| C3D4 | 2, 4, 8 | 0.82424, 0.26674, 0.08567 |
| C3D10 | 1, 2, 4 | 0.11072, 0.02233, 0.00328 |

The two errors can cancel locally. On the two-division linear mesh the combined maximum rose from 0.79635 K at 16 steps to 0.81316 K at 32 steps. Refine each variable separately. A separate steady test adds emissivity 0.8 at each face. Both element orders matched an independent scalar heat balance to within 0.000001 K. These comparisons cover constant material properties and the stated film conditions only.

## Reproduction on the synthetic wing

Use the middle resolution of the [wing series](WING_REFERENCE.md) with the shear fixture. Initialize at 293.15 K, hold Root there and apply 1 W to Rib. Assign 1 W/K to each of the four connections, 150 W/(m K), 900 J/(kg K) and 23 × 10⁻⁶/K to every synthetic alloy member. These are illustrative values.

| Element | Steady maximum K | Maximum K at 2 s, 10 steps | 20 steps | 40 steps | Stored / rejected W at 2 s, 10 steps |
| --- | ---: | ---: | ---: | ---: | ---: |
| C3D4 | 300.166 | 297.681 | 297.729 | 297.753 | 0.596 / 0.404 |
| C3D10 | 301.325 | 298.207 | 298.262 | 298.289 | 0.653 / 0.347 |

Both steady runs rejected 1 W. The difference between element orders warrants spatial refinement even as the time increments shrink. [Tests](../tests/test_fitted_heat.py) also cover a two-node energy balance, known contact drop, zero load and uniform heating of a fully restrained isotropic solid. Hardware data and an independent thermal field comparison remain open.

## Compare installed temperatures

Use the thermal measurement study with the same environment as the analysis.
Set specimen, instrument source, provenance (measured or manufactured), a
temperature_limit_k and conductance_limit_pct before comparing. Supply readings
as objects with sensor, member, point_mm (XYZ), step, temperature_k and
uncertainty_k. Use step zero for steady state. Transient data require two or
more output steps including the last. Sensor names bind to one location each.
For each joint supply a separate specimen ID, heat_w, drop_k and
uncertainty_w_k. The comparison adds absolute measurement uncertainty to
absolute prediction error before applying the limits. Interpolation uses the
named member's element and shape functions. Manufactured input is for software
verification only. This check does not substitute for the Elmer reference.

## Check the selected area

Use Edit surfaces in table to set member, signed outward normal, plane in
mm, ambient K, film coefficient and emissivity. Preview exposed area draws
the same clipped triangles used by the thermal quadrature. Opposite coplanar
members mask each other. A concealed interface cannot receive external film.
The sensor table accepts installed XYZ in mm, step, K and uncertainty in K.
Raw JSON stays available. Face joints and pressure footprints have matching
editors. On the retained pressure view the outline marks the declared
rectangle for the displayed marker and the fill is the transferred wall.
Undeclared wall areas stay unverified.
