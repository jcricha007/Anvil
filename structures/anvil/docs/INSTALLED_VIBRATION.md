# Installed vibration and mode tracking

In **HELIX installed assembly → Studies**, start with **Natural frequencies**. Use **Harmonic vibration sweep** on a physically restrained, linear baseline. The harmonic force multiplies the full applied nodal vector including gravity, pressure or equipment loads if present. For a shaker test, solve a separate unit-force case with the intended footprint and omit unrelated steady loads. Enter an amplitude scale, damping ratio (0.02 means 2%) and increasing samples in Hz. Zero Hz checks static reconstruction.

Each mode contributes its generalized force divided by its modal stiffness and the complex dynamic factor 1 − r² + 2iζr. The solver uses the installed consistent mass matrix, including translated equipment point masses. The reported amplitude is the largest displacement over phase at each node. The reported phase is for the indicated component. The layer shows per-member maxima at the largest sampled response. A frequency grid can miss a narrow peak. Increase the mode count, check the recovered static compliance and repeat over a finer grid before interpreting it. The warnings at 95% compliance and at the last retained mode are screening aids. This analysis omits changing contact, aerodynamic feedback and rotary equipment inertia.

## Preload, excitation spectra and transient response

**Prestressed vibration sweep** and **Transient vibration** share the same static solution and load vector. Enter a prestress multiplier of zero to use the original elastic stiffness. A factor of one adds geometric stiffness from the recovered solid stress at the baseline load. Negative factors reverse the linear stress state. The application checks the reduced stiffness before calculating the loaded modes. Reject an unstable tangent and examine buckling, loads and restraints first.

The sweep accepts rows of frequency in Hz, nonnegative amplitude multiplier and phase in degrees. Each multiplier and phase acts on the complete applied load vector. A positive ratio of critical damping is required. Review the loaded frequencies, effective masses, fraction of tangent compliance recovered, and the phase of the reported peak component. A zero response has no phase.

Transient studies start at rest about the chosen equilibrium. Enter a signed list of multipliers at equal steps in seconds. The first number applies at time zero. A constant nonzero list produces a sudden step. Intervening loads vary linearly. Include trailing zeros to observe free decay. Each modal time advance uses a matrix exponential. The output gives signed displacement at the largest moving node and per-member amplitudes at each sample. The governing node can move. Halve the time step and increase mode count before interpreting a peak.

Both studies assume small motions with linear joints. Stresses do not change contact state or material stiffness. The excitation uses one fixed spatial pattern. Time-varying pressure, centrifugal follower forces, multi-axis shaker histories and flutter require other models.

### Synthetic pulse check

Use the [finite face](FACE_TRANSFER.md) C3D10 shear model at level 2 and 16 divisions. With eight modes, 2% damping and baseline preload, the first frequency changed from 3746.323 Hz unloaded to 3746.178 Hz loaded. The tangent compliance recovery was 99.68%. Excite a triangular pulse with factors 0, 1 and 0 at 0, 80 and 160 microseconds, then hold zero to 600 microseconds. At both 2 and 1 microseconds per step the largest sampled response was 0.0057663 mm on Rib at 146 microseconds. Only the finer step met the 20-samples-per-cycle warning threshold for this modal basis. This comparison measures time sampling sensitivity on the fixture.

## Compare vibration measurements

Open **Studies → Compare vibration measurements** on a solved, restrained assembly. Identify the specimen revision, sensor calibration, support details, temperature and initial load. Include sensor masses in the model if they influence the test. Choose a prestress multiplier and more predicted modes than expected in the test band, up to 12. Set allowable frequency error in percent, minimum modal assurance criterion (MAC), assumed damping ratio and absolute damping ratio tolerance before viewing results.

The [comparison](../src/anvil/fitted_modal_test.py) takes two CSV files. These short examples demonstrate the format with manufactured data.

~~~csv
mode,sensor,member,x_mm,y_mm,z_mm,axis,ordinate
bend,port,Rib,-3,13,1,Z,0.98
bend,starboard,Rib,3,13,1,Z,1
bend,mid,Spar,0,6,0,Z,0.34
~~~

Supply a signed real shape from one isolated mode per test label. Use 3 to 64 distinct calibrated channels with a common scale, identical names and positions for each mode, and positive installed axes. Raw unsynchronized time samples cannot define a mode shape. Relative scaling and a simultaneous reversal of all signs are allowed. Sample enough locations to distinguish torsion and bending.

~~~csv
mode,time_s,amplitude
bend,0,1
bend,0.001,0.882
bend,0.002,0.779
bend,0.003,0.687
~~~

Use consecutive positive maxima relative to the settled offset in one free decay per mode. Supply at least four peaks and keep the same amplitude units throughout each trace. The time fit gives the damped period. The slope of log amplitude per cycle gives the logarithmic decrement and damping ratio, used to recover the undamped frequency. The software rejects a period variation over 10% or a log amplitude deviation over 0.1 from the fitted line. Inspect raw data for missed cycles, beating and clipping.

An assignment maximizes total squared normalized shape agreement without reusing a predicted mode. Inspect alternatives in both directions, signed shape residuals, frequency errors and damping errors separately. A competing MAC within 0.05 or predicted frequency separation below 0.1% triggers review. Resolve closely spaced modes with additional sensors or a separate subspace comparison. Unmatched model modes remain listed. A measured designation is the operator's declaration. Manufactured data always remain a software check.

### Cross-mesh check

On the synthetic C3D10 shear wing with finite faces at 16 divisions and baseline prestress, use all three axes at Rib (−3,13,1), Rib (3,13,1), Spar (0,6,0) and Skin (0,9,3) in mm. Take the first two shapes on level 3, reverse their order and flip the sign of one. Generate eight positive peaks per mode at 2% damping. Against six level 2 predictions both matches exceeded 0.99999 MAC. The frequency differences were 0.0753% and 0.0139% for modes 1 and 2. This checks interpolation and matching across meshes. Physical response and damping still require independent measurements.

## Match modes at fixed locations

After the [wing series](WING_REFERENCE.md), run this in PowerShell, replacing C3D4 with C3D10 for the second order. Enter probe coordinates in installed mm.

```powershell
'{"edge":["Skin",[2.31,0.87,3]],"seat":["Spar",[0,0.73,-0.43]],"tip":["Rib",[2,13,0]],"tip2":["Rib",[-2,13,0]],"skin":["Skin",[-3,8,3]],"web":["Spar",[0,6,0]]}' | Set-Content -Encoding ascii probes.json
$cases = 1,2,3 | ForEach-Object { (Get-ChildItem ".\shear-study\C3D4\$_" -Filter "installed-*" -Directory).FullName }
python -m anvil.fitted_vibration @cases --probes probes.json --count 4 --output linear-modes.json
```

The comparison requires matching inputs and pressure identities. It interpolates signed XYZ eigenvectors at the same probes, computes the modal assurance criterion (MAC) and assigns modes one to one across adjacent levels. Review scores below 0.90, competing scores within 0.05 and repeated frequencies. Probe-only matching can miss local modes. Inspect the full shape or a mode cluster separately.

## First mechanical shear comparison

On the fine C3D10 shear model, a unit scale and 2% assumed damping gave a largest sampled motion of 0.11696 mm at 3,584 Hz for 4, 8 and 12 modes. Static compliance recovery improved from 98.50% to 99.76%. The sample grid was 0, 1000, 3000, 3500, 3584, 3700, 4500 and 5000 Hz.

| Order | Nodes | Max displacement (mm) | First frequency (Hz) | Fourth frequency (Hz) | First positive buckling multiplier |
| --- | ---: | ---: | ---: | ---: | ---: |
| C3D4 | 192 | 0.004356 | 3669.0 | 16675.8 | 1772.5 |
| C3D4 | 924 | 0.004454 | 3645.4 | 14695.1 | 1735.2 |
| C3D4 | 2560 | 0.004502 | 3633.7 | 13860.7 | 1702.9 |
| C3D10 | 924 | 0.004531 | 3633.1 | 13010.5 | 1697.8 |
| C3D10 | 5460 | 0.004668 | 3580.6 | 12711.7 | 1605.1 |
| C3D10 | 16492 | 0.004658 | 3583.8 | 12714.5 | 1611.8 |

At six fixed points, the assigned MAC values were above 0.99 for these four modes. The linear fourth frequency remains sensitive to resolution. The table describes a synthetic 14 mm span specimen. An actual test still needs specimen dimensions, calibrated damping, measured boundary conditions and independent instrument readings. The buckling factors are linearized eigenvalues for the recorded load vector.

Summing the first four effective modal masses in each installed direction gives the following results. Each cell reports X, Y and Z in grams, converted from the per-mode kg values in the comparison record. The mass participating in Y is much smaller. Check more modes for excitation along Y even if the shear response is stable.

| Order | Coarse (g) | Middle (g) | Fine (g) |
| --- | --- | --- | --- |
| C3D4 | 0.7730, 0.1731, 0.7870 | 0.7720, 0.1724, 0.7871 | 0.7717, 0.1714, 0.7873 |
| C3D10 | 0.7713, 0.1710, 0.7876 | 0.7715, 0.1695, 0.7875 | 0.7716, 0.1695, 0.7875 |

## Repeat an acquisition

Choose Repeat vibration measurements. Copy the two modal comparison inputs,
including their original channel and peak CSVs. Use distinct acquisition IDs on
the same specimen. Set bounds for the frequency change in percent and the
absolute damping change. The check rematches modes and rejects a changed
fixture, preload, instrument layout or acceptance criteria. A repeat on a single
specimen measures repeatability only. Reserve independent specimens for validation.

Loaded sweeps and pulses accept one damping ratio per retained predicted mode.
Supply ratios in model frequency order. An empty list uses the global value.
Do not copy a partial or ambiguous match into the damping vector.
