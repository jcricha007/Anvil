# ANVIL and VALINOR project exchange

ANVIL stores the original UTF-8 bytes of each selected model in a portable project. Close the project in VALINOR before transfer. Every create, add, revise and extract operation needs a fresh output path. These operations never update the source file or run an analysis.

## Build the optional bridge

The native desktop and `--valinor preview` work without .NET. To exchange projects, use a trusted VALINOR checkout with its Windows x64 .NET 10 SDK and the M6 project library. From the Anvil repository root, adjust the first path for your checkout.

```powershell
$hostRoot = (Resolve-Path ..\VALINOR).Path
$python = ".\.venv\Scripts\python.exe"
dotnet build "$hostRoot\src\Valinor.Projects\Valinor.Projects.csproj" -c Release
if ($LASTEXITCODE) { throw "Build the VALINOR project library first" }
dotnet build integration\valinor\AnvilBridge.csproj -c Release -p:ValinorRoot="$hostRoot"
if ($LASTEXITCODE) { throw "ANVIL bridge build failed" }
```

Keep the Release directory together. A wheel installation or separate deployment can set `ANVIL_VALINOR_BRIDGE` to the absolute path of its trusted `AnvilBridge.exe`. The helper and project library stay local. A document cannot choose an executable.

## From the desktop

1. In 3D open **Exchange → VALINOR project copies**. For a project with multiple load cases, use **VALINOR** inside its structural editor so the entire project is captured. The classic desktop opens a separate browser for saved JSON files.
2. Choose **Current editor** or **Choose JSON** and then **New project**. The browser selects the verified copy. An editor snapshot leaves the original editor's save status intact.
3. To inspect an existing file, select **Browse project** or run `python run_anvil.py --open Frame.valinor`. Select a document and use **Review model**. The revision selector includes earlier project states. **Add to copy** and **Revise in copy** are available only on the current revision.
4. **Open a copy** asks for a fresh JSON path. Plane stress, 2D meshes and mesh projects, solid meshes, static, modal, linear buckling, nonlinear and structural projects open in a separate editor. ANVIL checks the digest again at launch. For other analysis inputs, use the saved JSON in the corresponding tool. **Extract JSON** always stops after saving.
5. Use **Add to copy** for a new document or **Revise in copy** to replace the selected document in a new file. Confirm its name and ID. Reopen the new project in VALINOR after the transfer finishes.

## Try a structural project from PowerShell

```powershell
$model = ".\structures\anvil\examples\structural-project.json"
& $python run_anvil.py --valinor preview $model
& $python run_anvil.py --valinor create $model Frame.valinor
$p = & $python run_anvil.py --valinor list Frame.valinor | ConvertFrom-Json
$p.documents | Format-Table id, name, owner, format, sequence, supported
$id = $p.documents[0].id
& $python run_anvil.py --valinor review Frame.valinor --expected $p.snapshot --document $id
& $python run_anvil.py --valinor extract Frame.valinor Edit.json --expected $p.snapshot --document $id
```

Open the extracted structural project in the 3D load-case editor and save the revised model to `Edit.json`. For a static, modal, buckling or nonlinear solid use **Open model**. For a plane-stress case use **Open case** in the classic desktop.

```powershell
& $python run_anvil.py --valinor revise Frame.valinor Edit.json Revised.valinor --expected $p.snapshot --document $id
& $python run_anvil.py --valinor add Frame.valinor .\structures\anvil\examples\modal-solid.json Pair.valinor --expected $p.snapshot
$q = & $python run_anvil.py --valinor list Revised.valinor | ConvertFrom-Json
$rev = $q.history[-1].id
& $python run_anvil.py --valinor extract Revised.valinor Original.json --expected $q.snapshot --document $id --revision $rev
```

- **List** exposes document IDs, owners, formats, sizes, hashes, edit sequences and revision IDs. Names may repeat. Use a document ID and the inspected project snapshot for a transfer. Reinspect after a project changes.
- **Add** creates a document. **Revise** retains its ID and name, advances its sequence and records the previous project contents in history. Use **Add** for an unrelated model. Only current documents can be revised. Historical versions support list, review and extract.
- **Review** verifies a selected model in temporary storage and returns counts and an identity digest. The summary contains no paths or case names. Draft validation confirms the saved structure only. It grants no permission to run a solver.
- The proposed owner is `anvil.fea`, the format is `anvil-model/1` and the producer is ANVIL `0.40.0`. The [model registry](../../structures/anvil/src/anvil/valinor_models.py) covers saved 2D cases, mesh projects, structural load cases, solids, dynamics, thermal, contact, shells, laminate and other native inputs. Each model must fit within 128 MiB. The whole project can be larger. Leave temporary disk space for the verified project and its chunks.
- ANVIL preserves other tools' documents and previous revisions as opaque content. Only the selected JSON file is collected. Linked geometry, solver folders, fitted assemblies and external evidence remain separate. Review saved model metadata before sharing a project.

## Hosted model review

The optional `AnvilBridge.exe --hosted` worker uses VALINOR's v1 framed protocol. Pass only the JSON text returned by **review** in a draft. The worker accepts a single document per process. It checks application `anvil.fea`, release `0.40.0`, protocol, request order, document ID and edit sequence. A review stays at sequence zero. Checkpoints can move the selection and scroll position. Undo returns the current state. An invalid request ends the process.

The [local view](view/index.html) presents the saved input counts, model digest and original review text. Counts are explicit records in the model. For example, load cases count entries of a structural project and a mesh recipe can have zero saved elements. No links, CAD files, external programs or analysis results are opened. Bind the selected model digest to the review before display. Full model bytes stay in the project library.

Use a VALINOR engineering build with ANVIL installed for the project tab and native editor. The local probe exercises the real view and protocol separately from installation. It targets the host view API with startup progress notifications.

## Native editor

The [Windows staging guide and live session contract](WORKBENCH.md) cover the optional native editor. A live connection uses the staged `--workbench` process and a dedicated working folder. The independent `--hosted` or `--review` mode only handles framed summaries. Never send a full model to the review channel.

## Local verification

Install the test dependencies from the [main guide](../../README.md). Build the extra test executable to exercise a real host save with unrelated content spanning multiple chunks, an unknown owner, a future format and an invalid model. Tests use temporary files.

```powershell
dotnet build tests\valinor\ProjectProbe.csproj -c Release -p:ValinorRoot="$hostRoot"
dotnet build tests\valinor-view\ReviewProbe.csproj -c Release -p:ValinorRoot="$hostRoot"
& $python -m pytest -c pytest.ini -q -rs tests
```

The optional view probe needs an interactive Windows desktop with the WebView2 runtime. It references the host's own local view, opens a review in wide and narrow windows off screen, checks selection, scrolling and recovery, and disposes its temporary browser profile. Unbuilt optional probes are reported as skips. Keep build outputs local.

On earlier VALINOR builds that do not recognize ANVIL, **Files** preserves and exports these documents. Staging alone does not register an application.

For solved HELIX assemblies, see [portable installed studies](../../structures/anvil/docs/PORTABLE_STUDY.md). The installed-study manifest and its attachments have a separate route from native model editing.
