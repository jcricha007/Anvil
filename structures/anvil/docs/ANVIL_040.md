# ANVIL 040: portable harmonic reconstruction workflows

The 037A harmonic kernel is now accessible through a versioned request schema,
headless reconstruction, portable recipe archives, checked inspection and SI CSV
export. No harmonic solver, stress field, desktop UI or convergence claim is added.

```powershell
python -m anvil schema harmonic
python -m anvil reconstruct-harmonic request.json --eigen CHECKED_MODAL_RUN --output NEW_ARCHIVE
python -m anvil inspect-harmonic NEW_ARCHIVE
python -m anvil export-harmonic-csv NEW_ARCHIVE --output NEW_FIELDS.csv
```

The request is `HarmonicRequest`, documented in ANVIL_037A.md. The source must
exactly match its unloaded eigen request, including density, mode count and
native timeout. Positive frequencies, positive modal damping, one real dead
force pattern and all 037A restrictions remain unchanged.

## Portable evidence

`anvil.harmonic_archives.create_harmonic_run(request, eigen_directory, output)`
copies only the checked source inventory into an embedded `eigen` directory.
The new archive holds a versioned request and a report binding the request,
eigen manifest, solver executable identity, frequency grid and phasor convention.
Publication reserves the destination exclusively after successful staged replay;
its checked report is published last. An interrupted publication may leave an
incomplete destination, which readers reject. A failed preparation
removes its own staging directory and never modifies the source. The output
must be new and outside the source archive.

`read_harmonic_run(directory, expected_report=None)` replays the complete native
eigen evidence and independently reconstructs all response fields on every read.
There is deliberately no cached response JSON to trust. The returned dictionary
contains `request`, `report`, `result` and `directory`; `result` contains the
037A complex displacement, velocity and acceleration arrays [frequency,node,3].
The archive can be moved without the original source directory or executable.
A supplied review snapshot must match the newly computed report exactly.

CSV export also replays before exclusively creating a new file outside the
archive. Rows identify frequency in Hz, zero-based node, x/y/z component and SI
quantity. Real/imaginary phasors, component peak amplitude and phase in radians
are exported for displacement (m), velocity (m/s) and acceleration (m/s^2).
Exact-zero components have a blank phase. Component amplitudes must not be
combined as a simultaneous vector peak. All amplitudes are peak, not RMS, and
the convention is real(F exp(+i omega t)).

## Limits and verification

Hashes establish integrity and identity, not authorship or physical accuracy.
Source native eigenanalysis is distinguished from analytical harmonic modal
reconstruction: `native_harmonic_executed` is always false. This workflow adds
no stress reconstruction, base motion, general damping, contact, plasticity,
prestress, mesh convergence or continuous-frequency peak guarantees.

Focused Windows tests cover the recorded native source, portable relocation,
manifest/request/native-output tampering, stale review state, constrained zeros,
zero loading, SI CSV/phase semantics, existing and nested output refusal, failed
staging cleanup and schema/CLI success and failure paths.

```powershell
python -m pytest tests/test_harmonic.py tests/test_harmonic_archives.py -q
```

Fresh native eigenbasis replay/export evidence and the final exact test counts
are reported in the PR. GUI and native harmonic solves are not applicable gates.
