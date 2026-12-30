# Carry a solved installed assembly in VALINOR

Build the [updated bridge](../../../integration/valinor/README.md) and use a closed project copy. Open **HELIX installed assembly → VALINOR study…** to open a saved installation. After solving, save a new project or add the study to a new copy of an existing project. Restore into a fresh folder. The original project stays intact.

The `anvil-installed/1` document identifies the reviewed inputs, materials, loads, mesh, result and optional selected Studies record. Each file has a UUID, size, relative name and SHA-256 digest. Individual `anvil-installed-file/1` documents use the project chunk store. The ordinary model editor still handles its own native formats. The installed study is opened through ANVIL's dedicated control, outside the live model autosave channel. Use the matching ANVIL bridge and workbench build.

- Captured files include the pinned kit and schedules, preview, mesh, displacement, stress, report and any retained pressure folder. When applicable the reference probes and selected study inputs, results and evidence travel with the case. Check pressure folders, material records and measurements for sensitive contents before sharing a project.
- The application replays the baseline before saving and after extracting. Missing or changed attachments prevent publication of a working folder. Reopened secondary results are saved records bound to that solution. Rerun them to verify a calculation independently. Export a separate project revision for each selected review you want to retain.
- A captured WHISPER bundle can be restored without the original job directory. The matching reader and dependencies are still required. No external solver executables are installed by reopening a project.

## Closed-file automation

Run in an environment with ANVIL installed. Read the snapshot again after every change. Select the study UUID from the filtered listing. For a past revision supply `--revision` to both list and open using the revision UUID from history. Only the current state can be revised.

```powershell
python -m anvil.valinor_study save .\installed-case --output .\A.valinor
$info = python -m anvil.valinor_study list .\A.valinor | ConvertFrom-Json
$id = $info.documents[0].id
python -m anvil.valinor_study open .\A.valinor --document $id --expected $info.snapshot --output .\restored
python -m anvil.valinor_study save .\restored --project .\A.valinor --document $id --expected $info.snapshot --output .\B.valinor
```

Supply `--selected` with the exported Studies JSON to include that review on a CLI save. Omitting it saves the baseline alone. Omit `--document` on save to add a separate installation. Use a new destination for each project and extraction. Closing the app or losing a reply near publication can leave a complete new copy. Check the destination before retrying.
