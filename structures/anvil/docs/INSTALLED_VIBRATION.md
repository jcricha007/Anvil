# Installed vibration and mode tracking

In **HELIX installed assembly → Studies**, start with **Natural frequencies**. Use **Harmonic vibration sweep** on a physically restrained, linear baseline. The harmonic force multiplies the full applied nodal vector including gravity, pressure or equipment loads if present. For a shaker test, solve a separate unit-force case with the intended footprint and omit unrelated steady loads. Enter an amplitude scale, damping ratio (0.02 means 2%) and increasing samples in Hz. Zero Hz checks static reconstruction.

Each mode contributes its generalized force divided by its modal stiffness and the complex dynamic factor 1 − r² + 2iζr. The solver uses the installed consistent mass matrix, including translated equipment point masses. The reported amplitude is the largest displacement over phase at each node. The reported phase is for the indicated component. The layer shows per-member maxima at the largest sampled response. A frequency grid can miss a narrow peak. Increase the mode count, check the recovered static compliance and repeat over a finer grid before interpreting it. The warnings at 95% compliance and at the last retained mode are screening aids. This analysis omits changing contact, aerodynamic feedback and rotary equipment inertia.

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
