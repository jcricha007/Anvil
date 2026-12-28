# ANVIL 037A: harmonic modal reconstruction foundation

This small increment adds a Python API and qualification script. It is **not a
native harmonic solver or desktop capability**. No CLI registration, workbench,
package-version change or transient behavior is included.

## Contract

`HarmonicRequest` accepts the existing constrained straight-sided C3D10 solid,
one isotropic elastic material, explicit positive density, stationary homogeneous
supports and one real dead-force pattern (nodal forces or surface resultants).
Pressure/follower loads and forces on constrained DOFs are rejected. One real
`load_factor` scales the peak force; zero permits a zero-response check.

There are 1-20 retained modes, one constant viscous modal damping ratio in
(0, 0.5], and 1-301 strictly increasing positive frequencies, at most 1e9 Hz.
At most 2,000,000 displacement-component/frequency samples are permitted. These
are resource/numerical limits, not a qualified physical frequency range. The
caller must choose a sufficient retained basis. Zero-frequency static response
and undamped resonances are deliberately excluded from this first contract.

No prestress, base motion, independent load channels, general damping matrices,
contact, plasticity, finite-deformation dynamics or nonlinear response is solved.

## Public Python API

```python
from anvil.harmonic import (
    HarmonicRequest, reconstruct_harmonic, component_fields, physical_field,
)

request = HarmonicRequest(
    case=loaded_solid_case, density_kg_m3=2700, modes=6,
    damping_ratio=0.02, frequencies_hz=[10, 20, 50, 100],
)
# Must exactly match request.eigen_request(), including timeout/mode count.
result = reconstruct_harmonic(request, checked_native_eigen_directory)
uz = result['displacement_m'][:, :, 2]
components = component_fields(uz)
physical_at_quarter_cycle = physical_field(result['displacement_m'][0], 1.5707963267948966)
```

`reconstruct_harmonic` replays the complete source eigenarchive before extracting
native shapes and the independent consistent-mass/stiffness matrices. It rejects
unmatched requests and restores exactly zero displacement, velocity and
acceleration on constrained DOFs. Output arrays have shape [frequency, node, 3].
The result identifies the source request and solver executable, explicitly records
`native_harmonic_executed=False`, and stays in memory. It does not create a sealed
harmonic archive or export a file. Source eigenarchive replay remains mandatory.

`modal_harmonic_response(omega_rad_s, shapes, mass, stiffness, force,
frequencies_hz, damping_ratio)` is a lower-level real-basis kernel. Shapes are
columns, force is a one-dimensional free-DOF vector, matrices are dense arrays or
the existing native `UpperMatrix`. Dense matrices must be symmetric positive
definite. Native matrices originate from the checked eigen workflow; the kernel
does not prove their full-spectrum definiteness. It independently mass-normalizes
columns, checks the mass Gram matrix, Rayleigh identity and matrix-norm backward
error using the existing eigen tolerances. Output fields are complex arrays
[frequency, DOF]. This supplied-basis API does not attest native provenance.

For f(t) = Re(F exp(+i Omega t)), each normalized coordinate is
q = (phi.T F)/(omega^2 - Omega^2 + 2i*zeta*omega*Omega).
Velocity is i*Omega*u and acceleration is -Omega^2*u. Force amplitudes are peak,
not RMS; frequency inputs are Hz and modal frequencies are radians/second.

`component_fields` returns real, imaginary, component peak amplitude and phase in
radians. Phase is null for exact-zero components. Tiny nonzero components retain
their mathematical phase, which should not be interpreted as robust near a
cancellation. `physical_field` selects real components at one common forcing
phase. Neither helper computes maximum vector displacement over a cycle.

No stress or von Mises amplitude is exposed. Computing von Mises from complex
component magnitudes would be physically misleading. Phase-resolved stresses,
cycle maxima, native harmonic fields and their qualification are future work.
Passing these checks establishes neither mesh/modal/frequency-grid convergence
nor a continuous-frequency peak bound or experimental validation.

## Tests and native-basis qualification

From `structures/anvil` with this checkout installed or `src` on PYTHONPATH:

```powershell
python -m pytest tests/test_harmonic.py -q
python scripts/Test-HarmonicBasis.py <checked-modal-eigen-child> --output basis-check.json
```

The script reads without modifying its source and exclusively creates the optional
output file outside that archive. It rejects an existing output. Its API is
`anvil.harmonic_acceptance.qualify_harmonic_basis(path)`. A standard native eigen
acceptance report identifies suitable children in `levels[].modal_directory`,
relative to its directory. No repeat eigen solve is necessary.

Qualification constructs F=M*phi_1 on free DOFs and compares reconstruction with
an independently written dimensionless SDOF expression at 0.01, 1 and 100 times
the first natural frequency, using 5% damping. It also checks exact constrained
zeros. This is **native eigenbasis plus analytical reconstruction**, not a
native harmonic response test. The 100x point tests the formula for deliberately
modal-selective forcing; it does not validate arbitrary high-frequency loading.

Tests cover SDOF asymptotes/resonance, an independently assembled MDOF complex
stiffness solve and mean-power balance, damped antiresonance, zero phase, repeated
mode rotations, sign/scale invariance, input/budget rejection, recorded native
archive replay, constrained fields and the qualification API. Native harmonic
DAT/FRD parsing and fresh steady-state native comparisons are not yet implemented.
