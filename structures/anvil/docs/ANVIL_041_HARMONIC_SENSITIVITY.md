# ANVIL 041: checked harmonic modal/frequency sensitivity

This increment makes the existing harmonic reconstruction foundation usable for
local basis and frequency-sampling studies. It does **not** execute a native
harmonic solve. The source is one complete, replay-checked unloaded native modal
archive; all response calculations retain the 037A physical envelope.

## User workflow

Prepare a JSON `HarmonicSensitivityRequest` with the existing `harmonic` request,
three strictly increasing `mode_counts` ending at `harmonic.modes`, and optional
relative/absolute tolerances. The harmonic request must exactly match the source
eigen request after removing forces, including its source mode count and timeout.
The original force pattern is used for each reduced reconstruction.

```python
from anvil.harmonic_studies import HarmonicSensitivityRequest

plan = HarmonicSensitivityRequest(
    harmonic=harmonic_request,  # e.g. six source modes
    mode_counts=[2, 4, 6],
    relative_tolerance=0.02,
    displacement_absolute_m=1e-12,
    velocity_absolute_m_s=1e-12,
    acceleration_absolute_m_s2=1e-12,
)
# harmonic_request.frequencies_hz is the coarse grid, 2-76 frequencies.
# Write plan.model_dump_json(indent=2) to a request JSON file.
```

From `structures/anvil` with `src` on PYTHONPATH:

```powershell
python -m anvil.harmonic_studies study-request.json CHECKED_EIGEN_DIRECTORY --output NEW_EVIDENCE.json
if ($LASTEXITCODE -ne 0) { throw 'Harmonic study failed.' }
```

The Python entry points are `study_harmonic_sensitivity(plan, eigen_directory)`
and `export_harmonic_sensitivity(plan, eigen_directory, output)`.
The exporter exclusively creates a new JSON outside the source archive. Existing
files, output inside the source, mismatched requests and corrupt native evidence
are refused. The source is not modified. JSON contains the full study request,
its SHA-256 digest, the exact validated source manifest SHA-256, source
eigen-request and solver-executable digests, every
sample grid, five response summaries, four comparison edges and explicit limits.
It is a generated evidence report, **not** a sealed portable archive or a reader
that independently verifies a supplied report. Recreate it from the retained
source archive to verify its numerical content. Hashes do not establish authorship.

## Five evaluations, two final acceptance edges

Each interval of the supplied coarse grid is split into 2 and 4 equal intervals.
The finest grid is limited to 301 samples and the existing 2,000,000
component-frequency budget. Unrepresentable distinct frequencies are rejected.

- All three modal prefixes are compared on the **same finest grid**. Each edge
  checks the maximum absolute complex-component difference (including phase),
  and the maximum change in the sampled cycle peak at any node.
- For the full source basis, 1x, 2x and 4x grid responses use exact subsets of the
  same reconstructed fields. Frequency edges check changes in each node's
  sampled cycle peak, not the tautological equality at coincident frequencies.
- All displacement, velocity and acceleration checks on the final modal edge
  and the final 2x-to-4x frequency edge must pass. The two earlier edges are
  diagnostics. Results with unmet criteria still export successfully and clearly
  say `local_sensitivity_criteria_not_met`; CLI exit 0 means successful evidence
  generation, not that numerical criteria passed.

Every check passes when `error <= absolute tolerance + relative tolerance * scale`.
The complex-component scale is the largest component amplitude across the pair.
The peak scale is the largest node cycle peak across both grids. Absolute
allowances are in m, m/s and m/s^2, respectively. The peak check reports its
worst node; a changing response at a different node cannot hide behind an
unchanged global maximum. A single global relative scale does not establish
relative accuracy at every near-zero node. A zero load-factor study is permitted
and exercises the lifecycle; its passing comparisons do not qualify nonzero loads.

The source mode count is an upper bound on this local study, not proof that all
important modes were retained. Prefixes splitting a pair with relative natural
frequency gap <= 0.1% are rejected. This avoids unstable selection within an
observed near-degenerate cluster; it cannot detect missing modes beyond the
source archive or guarantee every physical cluster has been identified.

## Physically correct vector cycle peaks

For complex xyz displacement `z`, the physical vector is
`real(z)*cos(theta) - imag(z)*sin(theta)`. Its exact maximum Euclidean norm over
forcing phase is the largest singular value of the 3x2 matrix
`[real(z), -imag(z)]`. `vector_cycle_peak` computes this through a scaled 2x2
Gram eigensolve and returns amplitude and one maximizing phase modulo pi.
Zero vectors use phase zero. Scaling avoids intermediate overflow/underflow;
nonfinite or unrepresentable results are rejected.

For example, `[1, i, 0]` has constant vector magnitude 1, not sqrt(2).
Taking the norm of component amplitudes incorrectly reports sqrt(2). This API
is also applied to velocity and acceleration phasors. The output summaries
identify a peak frequency, node and common forcing phase with SI amplitudes.

## Qualification and limitations

Tests compare exact peaks with independently computed SVD values, reconstruct
physical vectors at the returned maximizing phases, exercise coordinate rotation
and phase invariance, and cover extreme representable scales. Study tests cover
phase errors hidden by equal amplitudes, node swaps hidden by equal global peaks,
a resonance missed by a coarse grid, exact nested endpoints, native replay and
full-basis agreement with the existing adapter, zero load, identity/corruption,
cluster cutoffs, malformed inputs, output containment/non-overwrite, failed
criteria and CLI success/failure.

```powershell
python -m pytest tests/test_harmonic_studies.py tests/test_harmonic.py
if ($LASTEXITCODE -ne 0) { throw 'Harmonic regression failed.' }
```

The independent reference is the established modal reconstruction, not a new
native steady-state solve. No stress/von Mises response is inferred. There is no
GUI, base motion, general damping, nonlinear response, mesh convergence claim,
global modal convergence claim, experimental validation or continuous-frequency
peak bound. Even a stable sampled peak can miss a narrow resonance between all
three grids. Exact phase maxima apply only at the sampled frequencies.


## Windows verification (2026-11-09)

- Harmonic and sensitivity focused tests: 70 passed in 14.53 s.
- Fresh CalculiX 2.23 six-mode native eigenarchive reused for reconstruction:
  2/4/6-mode study on a 100-15,000 Hz band completed and exported. The final
  modal edge passed, while the final frequency edge failed. The report correctly
  retains unmet local criteria rather than calling that band qualified.
- The same source and grids with zero load factor exported passing zero-response
  evidence. This is a lifecycle check, not nonzero-load qualification.
- Source compilation and `git diff --check` passed. Combined stack regression is
  reported separately in the PR; GUI and native harmonic solves are not claimed.
