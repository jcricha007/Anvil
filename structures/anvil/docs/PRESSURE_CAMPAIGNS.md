# Reusable WHISPER pressure campaigns

ANVIL now authors and sequentially solves 2–16 pressure load cases from existing
WHISPER evidence, then retains a portable campaign that can be reopened without
the original source directories. This closes the single-case-to-campaign gap for
same-mesh linear-static solids. WHISPER remains responsible for generating CFD
flight cases; ANVIL does not alter Mach/angle inputs without a new CFD solve.

## Run a campaign

Open **Run pressure load campaign** from ANVIL's Exchange menu or Workflows.

1. Prepare the active structural mesh, material and restraints. The campaign uses
   these explicit common assumptions. Existing structural force/pressure loads
   are excluded so that each condition contains only its selected CFD pressures.
2. Add a WHISPER canonical run, Windows capsule or pressure bundle for every
   condition. Enter each label, wall marker and opposing pressure. A pressure
   bundle is recaptured from its retained source using those explicit settings.
   The optional initially-converged policy is separately selected per condition.
3. Select the target region and transfer method. Bounded projection uses the
   specified distance, plus the existing 30-degree normal / 3% area / 0.2 local
   offset criteria. Shared-boundary and coincident-planar methods retain their
   existing acceptance scopes.
4. **Review all pressures** captures and independently checks every source and
   transfer before any structural solver starts. Review lists force resultants
   and pressure hashes. A changed active model or authoring input requires review
   again before Run.
5. **Run campaign** executes CalculiX sequentially, with the selected timeout per
   case. Each solve is bound to its captured pressure and structural input hashes.
   The campaign stops at the first failure or cancellation. `campaign-run.json`
   retains pending/running/verified/failed/canceled case status; earlier native
   results and failed-attempt evidence remain available.
6. Successful completion creates a portable campaign and enables **View completed
   campaign**, which opens the common envelope viewer. The active workbench model
   is not replaced and SKYFALL's current-result job status is not promoted.

The request, every captured pressure packet, numerical transfer audit and native
case result remain in the run folder. Native solver selection comes from the
active executable setting, not an executable named inside a campaign document.

## Retain and reuse completed cases

Open **Pressure load campaigns** to add existing verified `one-way-*` case
archives, edit labels, compare governing fields, save a portable campaign or open
one previously saved. Mesh node order/coordinates/connectivity and isotropic
elastic constants must match; differing restraints remain explicit in the
source ledger. Labels can change without changing evidence identity.

**Save portable campaign** creates a new `pressure-campaign-*` directory containing
`campaign.json` and `cases/01`, `cases/02`, etc. All required CFD and FEA evidence
is copied as regular files, hashed and independently replayed. The manifest uses
relative case paths and evidence identities that exclude display labels and
filesystem locations. Move or copy the entire directory to another computer,
then Open campaign; original source paths are not needed for replay.

The campaign preserves the existing envelope export feature: scalar displacement,
nodal von Mises and unaveraged integration-point peak stress, with governing case
IDs and source identities. It does not combine load vectors, create a physical
equilibrium state from maxima, compare different meshes or assess strength.

## Project state, limits and interrupted work

The dialogs keep bounded raw drafts in `pressure_campaign` and
`pressure_campaign_run` tool documents. In SKYFALL these are authoring inputs and
external evidence references, not an embedded portable campaign or a successful
result. Restored drafts show no result until replay succeeds. Incomplete text
edits are preserved; engineering validation occurs at Review/Run/Save. To move
evidence with the project, save and move the separate portable campaign folder.

Campaign copies enforce 16 cases, bounded file/entry counts, 512 MiB per copied
member and the shared 128 GiB aggregate ceiling, while each native CFD/FEA
reader retains its stricter existing checks. Links/reparse points, special files,
unsafe paths and Windows case/name collisions are refused. Copying is chunked
and cancellable. Publication uses a fresh directory with atomic no-overwrite
semantics. A failed/canceled capture can leave a private `.pressure-campaign-*`
staging directory; it is never returned as a completed campaign.

Source edits after review are refused rather than silently adopted. The user can
explicitly remove/re-add a changed archived case to adopt its new evidence, then
compare again. Closing during a task requests cancellation and waits for worker
acknowledgement; late successful completions cannot replace a canceled display.

## Validation: December 9, 2026

The focused campaign/archive/batch/Qt selection passed **31 tests**, with one
Windows skip for unavailable symlink-creation privilege. The native Linux CI
selection includes the symlink check; optional Qt tests skip when GUI packages
are absent. Tests cover relocation, exact inventory, tampering, stable pins,
unsafe paths, copy budgets, per-case sequencing, failure/cancellation retention,
draft restoration, changed-model refusal and late Qt cancellation.

A retained native SU2 patch supplied 1 and 2 kPa gauge pressures. Two fresh
CalculiX 2.23 solves completed through the batch runner. Both cases, the generated
portable campaign, a relocated copy and the real Qt campaign viewer passed
independent replay. Measured second/first maximum ratios were:

| Field | Ratio |
|---|---:|
| Displacement magnitude | 1.99999910 |
| Nodal von Mises | 2.00000896 |
| Integration-point von Mises | 2.00000093 |

Evidence: `C:/workspace/anvil-campaign-native-run`. This is pressure-patch software
acceptance, not aircraft qualification. Aircraft load campaigns can use the same
runner once their source CFD and common structural interface pass their own gates.
