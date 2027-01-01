# ANVIL native workbench for VALINOR

The VALINOR engineering build supports ANVIL. Select an ANVIL model in a project and use **Show workbench** to edit it. This guide exercises the native editor separately from the host's signed installer. The [project browser](README.md) works independently with closed files. Older demo-only hosts cannot install or launch ANVIL.

## Stage a development build

Use Windows x64, a local CPython 3.12 environment with the workbench dependencies, the .NET 10 desktop runtime and a trusted VALINOR checkout. Build the [bridge and test probes](README.md) first. Run the following from the Anvil repository root with a new staging folder outside both repositories.

```powershell
$hostRoot = (Resolve-Path ..\VALINOR).Path
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$stage = Join-Path $env:TEMP ("anvil-stage-" + [guid]::NewGuid())
.\integration\valinor\Stage-Anvil.ps1 -ValinorRoot $hostRoot -Python $python -Output $stage
$env:ANVIL_TEST_STAGE = $stage
& $python -m pytest -c pytest.ini -q -rs tests/test_valinor_live.py
```

The script publishes the framework-dependent bridge, its project library and local review assets. It copies tracked ANVIL source, preset data, launcher and notices. It records the absolute interpreter path and SHA-256 in a local binding. **Keep this folder private.** The host must verify the entire staged package before launch. Python dependencies and optional solvers remain part of the trusted local environment. Restage after changing them. The script performs no installation or signing.

| Entry point on AnvilBridge.exe | Contract |
| --- | --- |
| `--probe` | Verify the interpreter, desktop imports, Vulcan preset and analytical extension. Expect `anvil.fea 0.41.0` and exit code zero. |
| `--standalone` | Start the independent 3D desktop. |
| `--hosted` or `--review` | Read-only v1 review frames in the local WebView2 page. |
| `--workbench` | Start one native editor for an existing project model with control messages over standard input and output. |
| No arguments | One closed-project transfer from the Python adapter. |

Read the release and build fingerprint in anvil-build.json. Verify the staged tree with
`python -I -B structures/anvil/src/anvil/release.py .` from the package root.
This identifies the shipped ANVIL code and data. Keep the signed host manifest for
the native bridge, interpreter and other files. The fingerprint does not replace host verification.

## Live session

The host owns the project, document ID, selection, history and save operation. Give each editor its own fresh local working directory outside the installed package. Verify the selected current document has owner `anvil.fea`, format `anvil-model/1` and a supported native input before staging its bytes as `input.json`. Keep historical revisions read-only. Do not pass filenames or program arguments from the document.

The live editor accepts static solids, modal and linear buckling models, nonlinear static solids and structural load-case projects. For other inputs use the project browser. Only the native model is synchronized. Geometry drafts, secondary dialogs, linked files, solver folders and result windows have separate lifetimes. The editor never starts an analysis on activation.

Start `AnvilBridge.exe --workbench` with both pipes redirected. Send one UTF-8 JSON object per line, at most 8192 bytes including the newline. Wait for each reply before sending another request. IDs start at 1 and advance by one. Check the reply ID and any `error` before updating the session. Allow time for the cold start of Python, Qt and CAD libraries.

| Action | Behavior |
| --- | --- |
| `open` | First request only. Supply a display `name` and the lowercase `sha256` of the exact input bytes. Verify the returned `summary` matches the selection. |
| `focus` | Bring the native editor forward. |
| `poll` | Read `dirty`, `save` and `close` flags. A dirty snapshot can be deferred until 1.5 seconds of idle time. Save and return requests bypass that delay. |
| `sync` | Validate and capture the current native model immediately. Use this before saving the project even if the last poll was clean. |
| `ack` | Send the accepted update's `sha256` after verifying and applying it to the same working document. The editor will wait for this acknowledgement before another snapshot. |
| `freeze` | Capture and hide the editor before close or handoff. Handle a returned update exactly as for sync. If capture fails, leave the project and editor open. |
| `resume` | Reopen after a canceled close or failed project save. Any outstanding update still needs acknowledgement. |
| `quit` | Allowed only after a successful freeze with no unacknowledged update. Wait for a `quit` reply and clean exit. |

On a new snapshot the reply includes a review `summary`. Read only `update-<request ID>.json` from the working directory. Verify type, size, digest and document sequence before committing the bytes, then send `ack`. An acknowledgement means the host has the working copy. A requested project save also needs the host's durable save. Preserve the previous project on conflict or failure. Never reuse an existing update path.

The native **Save in VALINOR** button and Ctrl+S request a host save. **Return to VALINOR** and window close request a managed close. Resume the editor if the user cancels. Incomplete inputs, an active solve or a modal dialog may postpone a snapshot. On pipe loss, the editor reappears offline with native save available. Retain the working folder until the editor exits and the host has preserved any needed updates.
