# ANVIL 023 — nonlinear spatial results and response history

Subsequent acceptance: John confirmed response-history selection, 3D rendering,
stress/plastic-strain markers, exact element/GP probes, increment switching and
physical-value independence from display scale on PR #248. The original local
validation record below is retained. Fresh native study qualification is
recorded separately in [024](ANVIL_024_NONLINEAR_STUDIES.md).

Base: merged ANVIL 022, PR #243, main `539cd6f0b085b31c0b9e91297cadb6bc15abd0bd`.
Package version: 0.23.0. Native solver and archive contracts remain unchanged.
Main was rechecked at `19b7bfdb4ad1cc02aee346a25c1622c9663ce768` before
publication; ANVIL was unchanged. The PR preserves that newer parent and its
unrelated PRISM changes.

## Delivered behavior

A completed, independently checked nonlinear archive now has three linked ways
to inspect an accepted increment: the existing SI summary, a response-history
plot/table, and an optional 3D view. The editable workbench case is unchanged.

- **Response history:** select a zero-based mesh node and signed Ux/Uy/Uz or
  displacement magnitude. Plot against pseudo-time load factor or an XYZ
  component of the whole-model applied-force resultant. Clicking a sample or
  table row selects the same increment everywhere. Only native accepted samples
  are connected; no zero state or failed cutback is synthesized. Zero-resultant
  loading can give a flat force curve; use load factor in that case. The plotted
  total force is not the load at the selected node or a work-conjugate force.
- **Spatial results:** nodal displacement components/magnitude on a quadratic
  tetrahedral grid; von Mises Cauchy stress and equivalent plastic strain on
  a separate cloud of the actual four integration points per element. The
  quadratic shape functions place these markers, including curved mid-edges.
  Stress is never extrapolated or averaged onto nodes. Color ranges rescale per
  increment, as the view label states.
- **Probe:** select element (zero-based) and Gauss point (one-based). Read the
  reference XYZ position, physical interpolated displacement, native global
  Cauchy tensor `(xx, yy, zz, xy, yz, zx)`, von Mises, equivalent plastic strain
  and physical `det(F)`. A white marker locates the selected sample.
- **Deformation:** scale 0 shows reference geometry; 1 shows actual deformation.
  Larger values exaggerate geometry only. Fields, probes and histories remain
  physical. The per-element minimum `det(F)` is taken over its four Gauss points
  using the actual displacement, independently of display scale. It measures
  local volume change; it is not a general mesh quality or accuracy certificate.
- **Lifecycle:** the viewer is created only on request and closed with the
  dialog. Qt-only summaries/history do not import VTK. All arrays returned for
  plotting are copies of the checked snapshot. Existing CSV/VTU export replays
  the source archive again and rejects tampering or replacement. VTU retains its
  existing physical arrays/reference geometry, not the visual exaggeration.

No new solver, material, load, contact or runtime dependency is introduced.
Nonlinear mesh/load-increment sensitivity is the next milestone. The prior
limits on constitutive accuracy, instability and physical failure still apply.

## Local validation

Focused checks: 82 passed, including real Qt widgets and offscreen Qt/VTK actor
routing. An independent affine-deformation oracle on a curved C3D10 element
checks quadrature coordinates and `det(F)` at display scales 0, 1 and 7.5.
Recorded native archives bind the force histories, field samples, probes and
increment identity. Tests also cover invalid selections, copy isolation,
negative/zero components, plot/table selection, optional-viewer failure,
close/reopen and byte-for-byte archive preservation. The history dialog was
visually inspected from a Qt capture.

Full suite: 682 passed / 91 skipped / 773 collected. Compileall and both
PowerShell entry points are checked locally; PowerShell syntax parsing is not
Windows execution. The cloud offscreen platform could not create an OpenGL
context: its Qt/VTK checks validate routing/data, not rendered 3D pixels.
Windows visual acceptance remains open. Fresh native CalculiX 2.23 execution
is not claimed here.

## Windows acceptance

From this PR's exact checkout, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\structures\anvil\scripts\Test-NonlinearResults.ps1 -DesktopChecks -Launch
```

The script makes a fresh Python 3.12 environment and a unique `runs/verify-023-*`
directory; records commit, source status, installed versions, every command's
exit code/logs, JUnit and `validation-summary.json`; runs the focused and full
suites plus the requested Qt/VTK routing checks. It shares the established 022
logging/installation code. Existing 022 invocations retain their default suite.

`-Launch` opens the **recorded plastic native fixture** in the checked archive
dialog. It is a historical result for reviewing the UI, not a new solve. In it:

1. Open **Response history**. Change node/component/load axis; click a sample
   and table row. Confirm the common increment selector and summary follow.
2. Open **Spatial results → Open 3D increment view**. Rotate/pan/zoom, inspect
   each field and switch increments. The stress/plastic fields show individual
   interior markers over the wireframe, with their own scalar bar.
3. Select an element/Gauss point. Set scale to 0, 1 and an exaggerated value.
   Marker positions change; physical probe values stay fixed within an increment.
4. Close/reopen, then export outside the source archive. Confirm the saved CSV
   and selected VTU refer to the intended increment. The original model/archive
   remains unchanged.

For a separate fresh native gate, rerun with
`-NativeChecks -CalculiX 'C:\path\to\ccx_2.23.exe'`.
That invokes the existing nonlinear benchmark acceptance and records its status
separately. It still does not substitute for engineering mesh/increment studies.

Share `validation-summary.json`, JUnit and top-level logs for review. The large
generated `venv` directory is not needed in the evidence bundle.
