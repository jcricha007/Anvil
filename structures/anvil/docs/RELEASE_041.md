# 0.41.0 candidate verification

1 January 2027 | Windows x64 | Python 3.12.10 | pytest 9.2.0

The local candidate combined Anvil main at
[d7a6d2e](https://github.com/jcricha007/Anvil/commit/d7a6d2e0e74f58e1b086f460201d95fcf467c187)
with the stack through [#37](https://github.com/jcricha007/Anvil/pull/37).
All 14 files changed by the concurrent printed CAD merge matched the GitHub
blobs. The combined application tree before the test harness was added was
`efe69e097fc878e6854ca2dc26b34c4e61af7d08`. The local build used existing
Windows dependencies, NumPy 2.5.5, SciPy 1.18.1, Gmsh 4.15.2, the retained
WHISPER and FOUNDRY readers, .NET 10 and the development bridge. This run
does not establish a clean installation.

## Package identity

[Stage-Anvil.ps1](../../../integration/valinor/Stage-Anvil.ps1) wrote
`anvil-build.json`. The 404 source, license, launcher and data inputs
matched the combined tree byte for byte. The fingerprint was unchanged
across the desktop and numerical probe.

```text
98d2071b0ac5cac6480674e1ae0422b9fb588f5db2c2975f5e30e3832fb7b490
```

This digest covers the enumerated inputs. Check the Python binding, bridge
and host independently. The staged package was local. No feed, installer
or production workstation was updated.

## Focused checks

| Selection | Passed | Limits |
| --- | ---: | --- |
| Initial release, portable project and material checks | 17 | Includes fresh-process restore and an offline pressure attachment |
| Pressure mapping and exposed surfaces | 37 | Planar and manufactured wall cases |
| Joint, adaptive and strength checks | 20 | Physical correlation remains required |
| Modal and dynamic response | 26 | Manufactured instrument records |
| Thermal | 33 | One separate ElmerSolver 26.2 check skipped |
| Print evidence | 7 | Synthetic measurements, changed job rejected in paired CLI check |
| Laminate, fatigue and installed studies | 33 | Includes straight C3D10 and signed failure intercepts |
| Flight comparison, feedback and exchange | 30 | Retained records and simulated dispatch |
| Editor and surface regression | 32 | Includes C3D4 and C3D10 area comparisons |
| Publication lifecycle | 1 | Three cancel, retry and replay cycles with overwrite rejection |
| Test reporting | 4 | Includes missing XML, skip, failure and error controls |

The combined Windows build passed 36 initial core checks, 20 host checks,
22 printed CAD and strength checks, and five FOUNDRY checks. Host checks
covered portable revision restore, invalid bindings, cancellation and five
desktop lifecycles. A separate form round trip verified the #28 reader and
changed-job rejection. The expanded core group passed 40 tests including
four reporting checks. All five native tests passed, including CalculiX,
Gmsh refinement and drilled contact.

After deduplicating JUnit class and test names across these overlapping
focused runs, 247 tests passed, one Elmer test was skipped and none
failed. This is targeted coverage across candidate revisions. The entire
historical suite was not repeated. The independent print-road follow-up
[#38](https://github.com/jcricha007/Anvil/pull/38) was outside this build.

The wing fixture rejected the concealed spar, gave 72 mm² on the skin
underside and 112 mm² on the top. The CalculiX film comparison ran. The
423-node, 184-element Elmer input was regenerated and checked with case SHA-256
`7d2b13616aa855887e36aa2b9285ef57f6b46c4caa68af0a0909d547b21e5610`.
The independent Elmer output, physical correlation, fresh aircraft CFD and
live two-way solver convergence remain open.

## Reproduce the release groups

Use the Windows workbench and test extras from the repo root. For the host,
set ANVIL_TEST_STAGE to the freshly staged folder and ANVIL_VALINOR_BRIDGE
to its AnvilBridge.exe. Supply the relevant ANVIL_CALCULIX_EXECUTABLE or
ANVIL_ELMER_EXECUTABLE for those groups. The print group requires #28.
Use the matching FOUNDRY, WHISPER and owned-process packages as applicable.

```powershell
python -B structures/anvil/scripts/Test-Release.py --output .runs/release --group core --group native --group host --group print --group foundry --group whisper
```

Select just one group for isolated work. Add `--group engineering` and
`--group desktop` for broader coverage. `--group all` also requires Elmer.
Each invocation creates a new timestamped directory. Preserve the JSON
summary, JUnit XML and log per group on the first run and every retry.
Requested groups return a failing exit status for a skip, failure, error,
empty suite or missing report. A passing group establishes only its named
coverage. Keep the source revision and tree, local changes, build fingerprint,
model and material revisions, limits, observed values and unresolved
evidence with each review.
