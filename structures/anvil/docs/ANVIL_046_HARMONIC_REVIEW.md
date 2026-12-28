# ANVIL 046: harmonic archive review

Open **File > Harmonic archive review** in `anvil-3d`. Select a portable harmonic
archive (request.json, run.json and embedded eigen source). Every load replays the
source and reconstructs fields. No cached harmonic fields or imported sensitivity
claims are trusted.

Select a sampled frequency, quantity and zero-based node. The table reports exact
common-phase vector cycle peaks at each sampled frequency, for the selected node
and all nodes. Component phasors use `real(z exp(+i omega t))` and SI units.
These are not bounds between frequencies.

Recompute local sensitivity with three increasing mode counts ending at the
archive mode count. This requires at least three source modes and 2-76 coarse
frequencies; near-repeated mode splits and computational budget violations remain
refused. Both final modal and frequency edges are shown as PASS/FAIL; full newly
computed evidence follows below. No source recipe is silently truncated or edited.
Displayed response remains on the original archived grid, not the refined comparison grid.
Explicit resonance-window editing is not exposed in this screen. Use the explicit
CLI refinement workflow in ANVIL 045 for resonance-grid changes.

Export the selected frequency as a checked 32-interval physical-time PVD cycle.
Choose a new file outside the source. Keep its uniquely named sibling frames
folder with the PVD. Existing files are never overwritten. The export replays the
reviewed snapshot before writing. Sensitivity rechecks the snapshot before and
after computation. Failed replay clears displayed evidence and disables export.

Operations run outside the Qt event loop. Controls and Close/Escape are disabled
while an operation completes; repeated calls are ignored. There is no mid-operation
cancellation. Canceling a file chooser leaves the previous review intact. Reopening
or loading another archive clears old evidence and resets node selection.

Validation: automated Qt offscreen interaction tests exercise replay, selection,
sensitivity, PVD export, canceled choosers, repeated calls, interrupted close,
failed load, source mutation, stale export and reload. This is not a ParaView GUI
acceptance result. No ParaView installation, native harmonic solve, stress
qualification, mesh convergence or continuous-frequency acceptance is claimed.
