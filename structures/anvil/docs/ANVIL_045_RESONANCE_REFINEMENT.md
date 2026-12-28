# ANVIL 045: explicit resonance-frequency refinement

This increment adds bounded user-selected frequency windows to the checked
harmonic sensitivity workflow. It retains the original coarse sample points,
band, source eigenbasis, forces, damping, modal prefixes and acceptance tolerances.
The baseline is recomputed and preserved, including failed criteria. The refined
study must still pass both final modal and frequency comparison edges.

## Use

Create a request with `study` containing the existing 041 sensitivity request and
`windows` containing explicit lower/upper frequency bounds and interval counts:

```python
from anvil.harmonic_refinement import HarmonicRefinementRequest, ResonanceWindow
plan = HarmonicRefinementRequest(
    study=existing_study,
    windows=[ResonanceWindow(lower_hz=4061.639539, upper_hz=4768.011633,
                             intervals=16)],
)
```

From `structures/anvil` with `src` on PYTHONPATH:

```powershell
python -m anvil.harmonic_refinement refinement-request.json CHECKED_EIGEN_DIRECTORY --output NEW_EVIDENCE.json
```

API: `study_harmonic_refinement(plan, eigen_directory)` and
`export_harmonic_refinement(plan, eigen_directory, output)`.
The generated JSON contains the full refinement request and digest, plus both
complete sensitivity evidence reports, their sampled grids, source identities,
peak responses, comparison errors and acceptance status. CLI exit 0 means that
evidence was generated, not that the numerical criteria passed. An unmet result
remains exportable. Recompute from retained native evidence to verify a report;
this JSON is not a sealed archive or an independently validated imported result.

## Bounds and safeguards

- 1–8 windows, each with 2–64 intervals, strictly within the original band.
- Union window samples with original coarse points; overlapping windows are
  allowed and exact duplicates removed. A no-op refinement is rejected.
- Existing limits remain: at most 76 coarse/301 fine frequencies and 2,000,000
  component-frequency samples per study. No budget is silently enlarged.
- The derived study again subdivides every interval into nested 1x/2x/4x grids.
  Unrepresentable subdivisions, including nearly coincident points, are rejected.
  Original coarse points remain, but their earlier intermediate samples need not.
- The original and refined studies both replay native evidence. Source manifest,
  eigen-request and executable identities must match between evaluations.
- Export is exclusive and outside the source; corrupt evidence and existing
  destinations are refused. The immutable source is never edited.

## Scientific interpretation

Windows are explicit sampling choices, not automatic discovery of every peak.
Use modal frequencies and observed response to choose them; retain broad-band
coverage. Modal frequencies need not equal response peaks. Exact cycle maxima
remain exact only over phase at each sampled frequency. Stable sampled maxima
can still miss narrow resonances. There is no continuous-frequency peak bound,
mesh/global-modal convergence, native harmonic solve or stress qualification.
No tolerance is relaxed and no failed baseline is hidden or overwritten.

## Windows verification, 2026-11-10

The retained six-mode CalculiX 2.23 eigenarchive from the 041 study was replayed.
The same 2/4/6 modal prefixes, load, damping ratio 0.02 and 100–15,000 Hz band were
used. Three explicit windows at ±8% of the in-band eigenfrequencies
4414.825585883613, 6048.802909187641 and 11972.561106776951 Hz, each with 16
intervals, produced 56 coarse / 221 fine frequencies.

The baseline final modal edge passed; its final frequency edge failed with
relative node-peak changes of 84.10%, 82.59% and 78.27% for displacement,
velocity and acceleration. The refined final modal and frequency edges both
passed the unchanged 2% criteria. Refined frequency changes were 0%, 0% and
0.07455%, respectively. Zero here only means the sampled maximum did not change
between the two compared grids; it does not prove continuous-frequency accuracy.
This is replay plus modal reconstruction, not a new native harmonic solve.

Focused tests exercise an independent analytical one-mode resonance, exact grid
nesting, retained settings, bad windows, budgets, corruption, changed identity,
exclusive exports, failed-criteria evidence and CLI strict JSON handling.
Independent read-only review found no blocking defects. Full regression results
are recorded in the draft PR. No ParaView GUI acceptance is claimed.
