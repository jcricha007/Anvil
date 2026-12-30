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

This model assumes isotropic constant properties and small displacements. It omits thermal mass from lumped equipment, contact opening, radiation, convection, flow heating and temperature-dependent strength. Use a restrained assembly with fixed connection sites. Floating pins and moving attachments require separate modeling. Review interpolation overshoot and refine the mesh and time step before interpreting local values.

## Reproduction on the synthetic wing

Use the middle resolution of the [wing series](WING_REFERENCE.md) with the shear fixture. Initialize at 293.15 K, hold Root there and apply 1 W to Rib. Assign 1 W/K to each of the four connections, 150 W/(m K), 900 J/(kg K) and 23 × 10⁻⁶/K to every synthetic alloy member. These are illustrative values.

| Element | Steady maximum K | Maximum K at 2 s, 10 steps | 20 steps | 40 steps | Stored / rejected W at 2 s, 10 steps |
| --- | ---: | ---: | ---: | ---: | ---: |
| C3D4 | 300.166 | 297.681 | 297.729 | 297.753 | 0.596 / 0.404 |
| C3D10 | 301.325 | 298.207 | 298.262 | 298.289 | 0.653 / 0.347 |

Both steady runs rejected 1 W. The difference between element orders warrants spatial refinement even as the time increments shrink. [Tests](../tests/test_fitted_heat.py) also cover a two-node energy balance, known contact drop, zero load and uniform heating of a fully restrained isotropic solid. Hardware data and an independent thermal field comparison remain open.
