# ANVIL UI and WHISPER workflow review

Reviewed against Oxcart `main` at `5ac57cc06353bbeef314b6ff7a77cc0eca2a1e06`.
There were no open pull requests at the start of this increment.

## Findings

ANVIL has broad analysis coverage: 3D static solids, nonlinear statics, modal and
buckling analyses, structural projects, bonded assemblies, bounded contact,
steady/transient thermal analysis, thermoelasticity, forced response, harmonic
review and sensitivity studies. Its checked archives and reusable services are
the right foundation for workflow improvements.

The main usability problem was discovery. Thirty-two unrelated commands shared
the File menu, while eight expanded/collapsed setup headings consumed the left
column. The viewport had no clear explanation of the next setup step. Different
analysis families still rely on separate dialogs and some prepared JSON requests.
The Tk home and Qt 3D workbench are still separate surfaces; a later navigation
increment should make this transition clearer without mixing their event loops.

The latest black/orange ANVIL branding and existing SKYFALL structural preparation
adapter are retained. This change is limited to ANVIL and calls WHISPER's public
export-verification API; it does not modify SKYFALL or WHISPER.

## Delivered in this increment

- Separate File, Analysis, Studies, Results and Exchange menus.
- Searchable workflow browser with Ctrl+K; Open/Save shortcuts and F11 viewport focus.
- One setup-workspace selector instead of stacked accordion headers, giving forms
  more vertical space. Existing panel ordering and analysis services are retained.
- Active-solid guidance for geometry, surface-only imports, changed geometry,
  supports, loads, unloaded modal setup and result review. Guidance is navigation,
  not solver qualification; native request checks remain authoritative.
- WHISPER exported-run review under Exchange. Verification runs on a cancellable
  background worker, replays the original evidence and displays execution,
  integrity, numerical status, physical-validation status, source hashes and
  available dimensionless coefficients. Rechecks pin the first accepted receipt.
  Failed review clears the displayed snapshot. The active solid is never edited.

## Using the WHISPER connection

Use a Python environment with both current ANVIL and WHISPER installed. From the
repository root, the additional optional package can be installed with
`python -m pip install -e aero/whisper`. ANVIL still starts without WHISPER;
only the exchange review requires it.

In SKYFALL, export an admitted retained WHISPER owned run using its existing
export workflow. In ANVIL choose **Exchange > Review WHISPER exported run**, then
select that exported folder (containing `receipt.json` and `source/`). A raw SU2
run, arbitrary CSV or standalone canonical run directory is not this format.

The first review checks self-consistency, not authenticity. The recheck uses the
receipt hash accepted during that dialog session. Numerical failure remains
visible as failure; missing coefficients remain unavailable. No coefficients are
converted into structural loads. This increment performs no CFD/FE solve and is
not two-way fluid-structure coupling.

## Next increments

1. **Guided study authoring:** unify analysis selection, materials, supports and
   load cases around the active model; replace the common prepared-JSON entry
   points with forms while preserving advanced request editing.
2. **Pressure-field exchange contract:** WHISPER owns export of physical surface
   pressure and topology, coordinate frame, pressure reference, units, geometry
   identity and immutable run provenance. Cp and integrated coefficients alone
   are insufficient for a distributed 3D structural load.
3. **3D load mapping and preview:** map onto explicit ANVIL exterior selections;
   measure coverage, offset, orientation, resultant force and moment. Show a
   preview before applying to a new load case and invalidate it on source/model
   edits. Independently qualify mapping on matching and nonmatching meshes.
4. **Shared-project lifecycle:** retain accepted CFD source and structural case
   identities in SKYFALL; show stale-source status and reopen the exact evidence.
5. **Results workspace:** consistent in-window review, visible units, comparison
   tables and a common export flow across static, thermal and dynamic studies.

Existing `anvil.transfer.transfer_pressure` targets flat shells in the global XY
plane. The preCICE reference workflow does not establish a general WHISPER-to-3D
solid interface. Neither is silently reused for unqualified 3D pressure mapping.

## Verification

The focused suite exercises workflow transitions, real Qt navigation and
cancellation, and actual WHISPER capture/finalize/export/replay APIs with a
manufactured history. It rejects modified reports, source histories and receipts;
it preserves failed numerical status and missing coefficients. These are software
and evidence-contract checks, not new physical validation.

From `structures/anvil`, with both source packages installed:

```powershell
python -m pytest tests/test_workbench_navigation.py tests/test_workbench_navigation_ui.py tests/test_whisper_exchange.py -ra
```

The Qt helper runs in an isolated offscreen process. The cross-application cases
skip explicitly when WHISPER is absent. Native solver checks remain separate.

Recorded local results for this increment:

- New navigation, Qt lifecycle and WHISPER contract tests: **10 passed**.
- Existing solid, background, structural-preparation, nonlinear and workbench
  regression batch: **57 passed**; its one screenshot failure under the offscreen
  platform also reproduced on untouched `main`.
- Rerunning the embedded workbench acceptance with the native Windows Qt platform:
  **2 passed**, including actual CalculiX static/modal/buckling operations, CAD and
  surface meshing, imports, exports, selection and screenshot capture.
- Branding: **8 passed, 2 skipped** due to unavailable Tcl/Tk resources in the
  execution environment. Qt branding and unchanged-logo checks passed.

One combined optional-GUI test invocation also terminated while importing the
existing Gmsh/PyCCX DLL stack after Qt imports. The nonlinear desktop checks
passed separately (**2 passed**) to avoid that native-library import interaction.
No passing software check is a new physical qualification.
